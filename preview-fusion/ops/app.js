/* Hidden read-only JFFL /ops/ monitoring dashboard controller. */
(function (root) {
  'use strict';

  const STORAGE_KEY = 'jfflOpsToken';
  const FETCH_TIMEOUT_MS = 15000;
  const utils =
    root.JFFLUtils || (typeof require === 'function' ? require('../shared/utils.js') : null);
  const esc = utils.esc;
  const debounce = (fn, ms) => (utils?.debounce ? utils.debounce(fn, ms) : fn);
  const Fmt = root.JFFLOpsFormat;
  const Net = root.JFFLOpsNetwork;

  const state = {
    token: '',
    overview: null,
    logs: null,
    network: null,
    networkError: '',
    health: null,
    healthStatus: null,
    healthLatencyMs: null,
    loading: false,
    runLeague: 'ALL',
    runFailedOnly: false,
    netHours: 24,
    netHost: 'ALL',
    netFailedOnly: false,
    netSwitchedOnly: false,
    netView: 'summary',
    logLevel: 'ALL',
    logQuery: '',
    logLines: 200,
    logNewestFirst: true,
    refreshSec: 30,
    refreshTimer: null,
    tickTimer: null,
  };

  const $ = (sel) => document.querySelector(sel);

  function loadToken() {
    try {
      return root.sessionStorage?.getItem(STORAGE_KEY) || '';
    } catch {
      return '';
    }
  }

  function saveToken(token) {
    state.token = token;
    try {
      if (token) root.sessionStorage?.setItem(STORAGE_KEY, token);
      else root.sessionStorage?.removeItem(STORAGE_KEY);
    } catch {
      /* ignore storage failures */
    }
  }

  function showGate(message = '', tone = '') {
    const gate = $('#ops-auth-gate');
    const dash = $('#ops-dashboard');
    const errEl = $('#ops-auth-error');
    const logoutBtn = $('#ops-logout-btn');
    const refreshBtn = $('#ops-refresh-btn');
    if (gate) gate.hidden = false;
    if (dash) dash.hidden = true;
    if (logoutBtn) logoutBtn.hidden = true;
    if (refreshBtn) refreshBtn.hidden = true;
    if (errEl) {
      errEl.textContent = message;
      errEl.dataset.tone = tone;
      errEl.hidden = !message;
    }
    stopAutoRefresh();
  }

  function showDashboard() {
    const gate = $('#ops-auth-gate');
    const dash = $('#ops-dashboard');
    const logoutBtn = $('#ops-logout-btn');
    const refreshBtn = $('#ops-refresh-btn');
    if (gate) gate.hidden = true;
    if (dash) dash.hidden = false;
    if (logoutBtn) logoutBtn.hidden = false;
    if (refreshBtn) refreshBtn.hidden = false;
  }

  function isDashboardUnlocked() {
    const dash = $('#ops-dashboard');
    return Boolean(state.overview) && Boolean(dash) && !dash.hidden;
  }

  function setGateBusy(busy) {
    if (isDashboardUnlocked()) return;
    const tokenInput = $('#ops-token-input');
    const submitBtn = $('#ops-auth-form button[type="submit"]');
    if (tokenInput && 'disabled' in tokenInput) {
      tokenInput.disabled = busy;
    }
    if (submitBtn && 'disabled' in submitBtn) {
      submitBtn.disabled = busy;
      submitBtn.textContent = busy ? '验证中…' : '解锁监控面板';
    }
  }

  function reportFailure(message) {
    if (isDashboardUnlocked()) {
      setStatusText(message, 'error');
      return;
    }
    saveToken('');
    showGate(message, 'error');
  }

  function describeHttpFailure(status, data) {
    const detail =
      data && typeof data === 'object' && typeof data.detail === 'string' && data.detail.trim()
        ? `：${data.detail.trim()}`
        : '';
    if (status === 404) {
      return `监控接口不存在（HTTP 404），请确认反向代理已转发 /api/ops/* 且服务版本已更新${detail}`;
    }
    if (status === 502 || status === 504) {
      return `后端服务暂时无响应或网关超时（HTTP ${status}），可能正在重启或执行同步，请稍后重试${detail}`;
    }
    return `请求监控接口失败（HTTP ${status}）${detail}`;
  }

  async function apiFetch(url) {
    const hasAbort = typeof AbortController !== 'undefined';
    const controller = hasAbort ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS) : null;
    try {
      const resp = await fetch(url, {
        method: 'GET',
        cache: 'no-store',
        headers: {
          Authorization: `Bearer ${state.token}`,
        },
        ...(controller ? { signal: controller.signal } : {}),
      });
      let data = null;
      try {
        data = await resp.json();
      } catch {
        data = null;
      }
      return { status: resp.status, ok: resp.ok, data };
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }

  async function fetchHealth() {
    const t0 =
      typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    const elapsed = () => {
      const t1 =
        typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
      return Math.max(0, Math.round(t1 - t0));
    };
    const hasAbort = typeof AbortController !== 'undefined';
    const controller = hasAbort ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS) : null;
    try {
      const resp = await fetch('/api/health', {
        method: 'GET',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      let data = null;
      try {
        data = await resp.json();
      } catch {
        data = null;
      }
      return { status: resp.status, ok: resp.ok, latencyMs: elapsed(), data };
    } catch {
      return { status: 0, ok: false, latencyMs: elapsed(), data: null };
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }

  async function copyText(text) {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        /* fallback below */
      }
    }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', 'readonly');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }

  function setStatusText(text, tone = '') {
    const el = $('#ops-last-updated');
    if (!el) return;
    el.textContent = text;
    el.dataset.tone = tone;
  }

  function badgeHtml(label, tone = 'muted') {
    return `<span class="ops-badge ops-tone-${esc(tone)}">${esc(label)}</span>`;
  }

  function buildNetworkQuery() {
    const qs = new URLSearchParams({
      hours: String(state.netHours),
      limit: '100',
    });
    if (state.netHost && state.netHost !== 'ALL') qs.set('host', state.netHost);
    if (state.netFailedOnly) qs.set('failed_only', 'true');
    if (state.netSwitchedOnly) qs.set('switched_only', 'true');
    return qs.toString();
  }

  function syncNetHostOptions(hosts) {
    const sel = $('#ops-net-host');
    if (!sel) return;
    const list = Array.isArray(hosts) ? hosts.filter(Boolean) : [];
    const prev = state.netHost;
    sel.innerHTML = [
      '<option value="ALL">全部 Host</option>',
      ...list.map((h) => `<option value="${esc(h)}">${esc(h)}</option>`),
    ].join('');
    sel.value = list.includes(prev) ? prev : 'ALL';
    state.netHost = sel.value;
  }

  function renderActiveJob(ov) {
    const box = $('#ops-active-job');
    if (!box || !Net) return;
    const job = ov?.activeJob || { state: 'idle' };
    const st = String(job.state || 'idle').toLowerCase();
    box.hidden = false;
    box.dataset.state = st;
    box.innerHTML = Net.renderActiveJobHtml(job, Fmt, esc);
  }

  function renderNetwork() {
    const badge = $('#ops-net-policy-badge');
    const summaryBar = $('#ops-net-summary-bar');
    const metaEl = $('#ops-net-meta');
    const body = $('#ops-net-body');
    if (!Net || !body) return;

    document.querySelectorAll('[data-net-view]').forEach((btn) => {
      const mode = btn.getAttribute('data-net-view') || 'summary';
      btn.classList.toggle('active', mode === state.netView);
    });

    if (state.networkError) {
      if (summaryBar) summaryBar.innerHTML = '';
      if (metaEl) metaEl.textContent = '';
      body.innerHTML = `<div class="ops-empty">${esc(state.networkError)}</div>`;
      return;
    }

    const data = state.network;
    if (!data) return;
    syncNetHostOptions(data.availableHosts);

    if (badge) {
      const pol = Net.describeTunnelPolicy(data.tunnelPolicy);
      badge.textContent = pol.label;
      badge.title = pol.detail || '';
      badge.className = `ops-badge ops-tone-${pol.tone}`;
    }
    if (summaryBar) {
      summaryBar.innerHTML = Net.renderNetworkSummaryBarHtml(data, Fmt, esc);
    }
    if (metaEl) {
      const pol = Net.describeTunnelPolicy(data.tunnelPolicy);
      const parts = [];
      if (data.exists) {
        parts.push(`窗口内 ${data.totalInWindow ?? 0} 条 · 匹配 ${data.matched ?? 0} 条`);
        if (data.updatedAtUtc) {
          parts.push(
            `最近写入 ${Fmt.formatLocal(data.updatedAtUtc)} (${Fmt.getTimeZoneLabel({ date: data.updatedAtUtc })})`
          );
        }
      } else {
        parts.push('尚未生成 network-route.jsonl');
      }
      if (pol.detail) parts.push(pol.detail);
      metaEl.textContent = parts.join(' · ');
    }
    body.innerHTML = Net.renderNetworkTableHtml(data, state.netView, Fmt, esc);
  }

  function renderKpis(ov) {
    const box = $('#ops-kpis');
    if (!box || !ov) return;
    const svc = ov.service || {};
    const sched = ov.scheduler || {};
    const db = ov.database || {};
    const cache = ov.pbpCache || {};
    const phaseInfo = Fmt.describePhase(sched.phase, sched.paused, sched.enabled);
    const counts = db.counts || {};

    const nextTarget = sched.nextCheckAtUtc || null;
    const nextLocal = nextTarget ? Fmt.formatLocal(nextTarget) : '暂无计划';
    const nextTz = nextTarget ? Fmt.getTimeZoneLabel({ date: nextTarget }) : '';
    const nextCountdown = nextTarget ? Fmt.formatCountdown(nextTarget) : '—';

    box.innerHTML = `
      <article class="ops-kpi">
        <div class="ops-kpi-label">服务实例</div>
        <div class="ops-kpi-value">${esc(String(svc.env || '—').toUpperCase())} ${svc.commit ? `<span class="ops-mono ops-kpi-sub">${esc(svc.commit)}</span>` : ''}</div>
        <div class="ops-kpi-meta">运行时长 ${esc(Fmt.formatDuration(svc.uptimeSec))} · 托管 ${esc(svc.siteDirMode || '—')}</div>
      </article>
      <article class="ops-kpi">
        <div class="ops-kpi-label">自动同步状态</div>
        <div class="ops-kpi-value">${badgeHtml(phaseInfo.label, phaseInfo.tone)}</div>
        <div class="ops-kpi-meta">${sched.daemonRunning ? '后台线程运行中' : sched.source === 'persisted_file' ? '读取状态文件快照' : '后台线程未运行'}${svc.paused ? ' · 暂停开关生效' : ''}</div>
      </article>
      <article class="ops-kpi">
        <div class="ops-kpi-label">下次探针检查</div>
        <div class="ops-kpi-value ops-mono" data-live-countdown="${esc(nextTarget || '')}">${esc(nextCountdown)}</div>
        <div class="ops-kpi-meta">${esc(nextLocal)}${nextTarget ? ` (${esc(nextTz)})` : ''}</div>
      </article>
      <article class="ops-kpi">
        <div class="ops-kpi-label">数据库 / 图鉴 / 缓存</div>
        <div class="ops-kpi-value">${db.ready ? esc(Fmt.formatBytes(db.sizeBytes)) : '未就绪'}</div>
        <div class="ops-kpi-meta">${db.ready ? `${esc(db.journalMode || '').toUpperCase()} · 图鉴 ${esc(counts.atlas_players ?? 0)} 人` : '等待初始化'} · PBP ${esc(cache.fileCount ?? 0)} 文件 (${esc(Fmt.formatBytes(cache.totalBytes))})</div>
      </article>
    `;
  }

  function renderScheduler(ov) {
    const box = $('#ops-scheduler-body');
    const sourceBadge = $('#ops-scheduler-source');
    if (!box || !ov) return;
    const sched = ov.scheduler || {};
    const phaseInfo = Fmt.describePhase(sched.phase, sched.paused, sched.enabled);
    if (sourceBadge) {
      const label =
        sched.source === 'live'
          ? '实时内存状态'
          : sched.source === 'persisted_file'
            ? '持久化快照'
            : '未启动';
      sourceBadge.textContent = label;
      sourceBadge.className = `ops-badge ops-tone-${sched.source === 'live' ? 'ok' : 'muted'}`;
    }

    const noteHtml =
      sched.source !== 'live'
        ? `<div class="ops-callout ops-tone-muted">当前实例未开启自动同步调度器，下方展示为磁盘状态文件（或空态）的只读快照。</div>`
        : '';

    const etagRaw = sched.lastPbpEtag ? String(sched.lastPbpEtag) : '';
    const etagShort = etagRaw.length > 22 ? `${etagRaw.slice(0, 22)}…` : etagRaw || '—';
    const lastRunStatus = sched.lastRunStatus
      ? Fmt.describeRunStatus(sched.lastRunStatus, 0)
      : null;

    box.innerHTML = `
      ${noteHtml}
      <div class="ops-phase-row">
        ${badgeHtml(phaseInfo.label, phaseInfo.tone)}
        <span class="ops-phase-hint">${esc(phaseInfo.hint)}</span>
      </div>
      <dl class="ops-kv-grid">
        <div>
          <dt>目标比赛日</dt>
          <dd class="ops-mono">${esc(sched.targetGameday || '—')}</dd>
        </div>
        <div>
          <dt>下次探针 (${esc(Fmt.getTimeZoneLabel({ date: sched.nextCheckAtUtc }))})</dt>
          <dd class="ops-mono">${esc(Fmt.formatLocal(sched.nextCheckAtUtc))}</dd>
        </div>
        <div>
          <dt>退避重试计数</dt>
          <dd class="ops-mono">${esc(sched.retryAttempt ?? 0)} / 8</dd>
        </div>
        <div>
          <dt>熔断 / 冷却</dt>
          <dd>${sched.cooldownReason ? `${badgeHtml(sched.cooldownReason, 'error')} ${sched.cooldownUntilUtc ? `<span class="ops-mono">${esc(Fmt.formatLocal(sched.cooldownUntilUtc))}</span>` : '<span class="ops-muted">待更新配置</span>'}` : '无'}</dd>
        </div>
        <div>
          <dt>最近已同步比赛日</dt>
          <dd class="ops-mono">${esc(sched.lastSyncedGameday || '—')}</dd>
        </div>
        <div>
          <dt>最近开新周日期</dt>
          <dd class="ops-mono">${esc(sched.lastWeekOpenDate || '—')}</dd>
        </div>
        <div>
          <dt>最近一次执行</dt>
          <dd>${sched.lastRunAtUtc ? `<span class="ops-mono">${esc(Fmt.formatLocal(sched.lastRunAtUtc))}</span> · <span data-live-relative="${esc(sched.lastRunAtUtc)}">${esc(Fmt.formatRelativeTime(sched.lastRunAtUtc))}</span>` : '—'} ${lastRunStatus ? badgeHtml(lastRunStatus.label, lastRunStatus.tone) : ''}</dd>
        </div>
        <div>
          <dt>上游 PBP ETag</dt>
          <dd class="ops-mono" title="${esc(etagRaw)}">${esc(etagShort)}</dd>
        </div>
      </dl>
      ${sched.lastRunDetail ? `<div class="ops-detail-line">说明：${esc(sched.lastRunDetail)}</div>` : ''}
    `;
  }

  function renderFreshness(ov) {
    const box = $('#ops-freshness-body');
    if (!box || !ov) return;
    const db = ov.database || {};
    const cache = ov.pbpCache || {};
    const counts = db.counts || {};
    const leagues = Array.isArray(db.leagues) ? db.leagues : [];
    const atlasSeasons = Array.isArray(db.atlasSeasons) ? db.atlasSeasons : [];
    const cacheFiles = Array.isArray(cache.files) ? cache.files : [];

    const leagueCards = leagues.length
      ? leagues
          .map(
            (l) => `
        <div class="ops-mini-card">
          <div class="ops-mini-top">
            <strong>${esc(l.name || l.slug)}</strong>
            <span class="ops-badge ops-tone-ok">S${esc(l.season)} · W${esc(l.week)}</span>
          </div>
          <div class="ops-mini-meta ops-mono">${esc(Fmt.formatLocal(l.updatedAt))}</div>
          <div class="ops-mini-sub" data-live-relative="${esc(l.updatedAt || '')}">${esc(Fmt.formatRelativeTime(l.updatedAt))}</div>
        </div>`
          )
          .join('')
      : '<div class="ops-empty">暂无已入库联盟数据</div>';

    const cacheRows = cacheFiles.length
      ? cacheFiles
          .map(
            (f) => `
        <tr>
          <td class="ops-mono">${esc(f.name)}</td>
          <td class="ops-num ops-mono">${esc(Fmt.formatBytes(f.sizeBytes))}</td>
          <td class="ops-mono">${esc(Fmt.formatLocal(f.updatedAtUtc))}</td>
        </tr>`
          )
          .join('')
      : '<tr><td colspan="3" class="ops-empty">暂无本地 PBP 缓存文件</td></tr>';

    box.innerHTML = `
      <div class="ops-subhead">多盟快照新鲜度</div>
      <div class="ops-mini-grid">${leagueCards}</div>

      <div class="ops-subhead">SQLite 与球员图鉴</div>
      <div class="ops-mini-grid">
        <div class="ops-mini-card">
          <div class="ops-mini-top">
            <strong>${esc(db.dbName || 'SQLite')}</strong>
            ${badgeHtml(db.ready ? `WAL · ${Fmt.formatBytes(db.sizeBytes)}` : '未就绪', db.ready ? 'ok' : 'error')}
          </div>
          <div class="ops-mini-meta">文档 ${esc(counts.league_documents ?? 0)} · 历史快照 ${esc(counts.league_snapshots ?? 0)} · 运行记录 ${esc(counts.sync_runs ?? 0)}</div>
          <div class="ops-mini-sub">最近入库：${esc(Fmt.formatLocal(db.lastIngestAt))}</div>
        </div>
        <div class="ops-mini-card">
          <div class="ops-mini-top">
            <strong>球员数据图鉴</strong>
            ${badgeHtml(atlasSeasons.length ? `${atlasSeasons[0]} 赛季` : '未入库', atlasSeasons.length ? 'ok' : 'warn')}
          </div>
          <div class="ops-mini-meta">球员索引 ${esc(counts.atlas_players ?? 0)} 人 · 元数据 ${esc(counts.atlas_meta ?? 0)} 份</div>
          <div class="ops-mini-sub">games.parquet：${cache.gamesReady ? '已就绪' : '缺失'}</div>
        </div>
      </div>

      <div class="ops-subhead">PBP 缓存文件（${esc(cache.fileCount ?? 0)} 个 · ${esc(Fmt.formatBytes(cache.totalBytes))}）</div>
      <div class="ops-table-wrap">
        <table class="ops-table">
          <thead>
            <tr><th>文件名</th><th class="ops-num">大小</th><th>更新时间 (${esc(Fmt.getTimeZoneLabel())})</th></tr>
          </thead>
          <tbody>${cacheRows}</tbody>
        </table>
      </div>
    `;
  }

  function syncLeagueFilterOptions(runs) {
    const sel = $('#ops-runs-league');
    if (!sel) return;
    const leagues = Array.from(new Set(runs.map((r) => r.league).filter(Boolean))).sort();
    const prev = state.runLeague;
    const options = [
      `<option value="ALL">全部联盟</option>`,
      ...leagues.map((slug) => `<option value="${esc(slug)}">${esc(slug)}</option>`),
    ];
    sel.innerHTML = options.join('');
    sel.value = leagues.includes(prev) ? prev : 'ALL';
    state.runLeague = sel.value;
  }

  function renderRuns(ov) {
    const tbody = $('#ops-runs-tbody');
    const summaryEl = $('#ops-runs-summary');
    if (!tbody || !ov) return;
    const allRuns = Array.isArray(ov.syncRuns) ? ov.syncRuns : [];
    syncLeagueFilterOptions(allRuns);

    const filtered = allRuns.filter((r) => {
      if (state.runLeague !== 'ALL' && r.league !== state.runLeague) return false;
      if (state.runFailedOnly && Number(r.exitCode || 0) === 0) return false;
      return true;
    });

    if (summaryEl) {
      summaryEl.textContent = `显示 ${filtered.length} / ${allRuns.length} 条记录`;
    }

    if (!filtered.length) {
      tbody.innerHTML =
        '<tr><td colspan="7" class="ops-empty">当前筛选条件下暂无同步记录</td></tr>';
      return;
    }

    tbody.innerHTML = filtered
      .map((r) => {
        const st = Fmt.describeRunStatus(r.status, r.exitCode);
        const drift =
          typeof r.scheduleDriftMin === 'number'
            ? `${r.scheduleDriftMin >= 0 ? '+' : ''}${r.scheduleDriftMin.toFixed(1)}m`
            : '—';
        const steps = r.steps && typeof r.steps === 'object' ? Object.entries(r.steps) : [];
        const hasDetail = steps.length > 0 || r.error || r.failedStage;
        const stepPills = steps
          .map(([name, info]) => {
            const sInfo = info && typeof info === 'object' ? info : {};
            const sRc = typeof sInfo.exitCode === 'number' ? sInfo.exitCode : 0;
            const sDur =
              typeof sInfo.durationSec === 'number'
                ? ` · ${Fmt.formatDuration(sInfo.durationSec)}`
                : '';
            return `<span class="ops-step-pill ops-tone-${sRc === 0 ? 'ok' : 'error'}">${esc(name)}: ${esc(sInfo.status || (sRc === 0 ? 'OK' : 'FAIL'))}${esc(sDur)}</span>`;
          })
          .join('');
        const detailHtml = hasDetail
          ? `<details class="ops-run-details">
              <summary>查看阶段</summary>
              <div class="ops-step-list">${stepPills || '<span class="ops-muted">无分阶段明细</span>'}</div>
              ${r.failedStage ? `<div class="ops-run-error">失败阶段：${esc(r.failedStage)}</div>` : ''}
              ${r.error ? `<div class="ops-run-error">${esc(r.error)}</div>` : ''}
            </details>`
          : '<span class="ops-muted">—</span>';

        return `
          <tr>
            <td class="ops-mono">${esc(Fmt.formatLocal(r.startedAt))}</td>
            <td><span class="ops-badge ops-tone-muted">${esc(r.league || 'all')}</span></td>
            <td class="ops-mono">${esc(r.trigger || '—')}</td>
            <td class="ops-mono">${esc(r.checkpoint || '—')} <span class="ops-muted">(${esc(drift)})</span></td>
            <td>${badgeHtml(st.label, st.tone)}${r.changed ? ' <span class="ops-changed-dot" title="数据有变更">●</span>' : ''}</td>
            <td class="ops-num ops-mono">${esc(Fmt.formatDuration(r.durationSec))}</td>
            <td>${detailHtml}</td>
          </tr>`;
      })
      .join('');
  }

  function renderLogs() {
    const metaEl = $('#ops-log-meta');
    const container = $('#ops-log-list');
    const counts = state.logs?.levelCounts || {};
    if (container && !state.logs) return;

    const btnMap = {
      ALL: `全部 (${state.logs?.totalScanned ?? 0})`,
      INFO: `INFO (${counts.INFO ?? 0})`,
      WARN: `WARN (${counts.WARN ?? 0})`,
      ERROR: `ERROR (${counts.ERROR ?? 0})`,
    };
    document.querySelectorAll('[data-log-level]').forEach((btn) => {
      const lvl = btn.getAttribute('data-log-level') || 'ALL';
      btn.textContent = btnMap[lvl] || lvl;
      btn.classList.toggle('active', lvl === state.logLevel);
    });

    if (metaEl && state.logs) {
      metaEl.textContent = state.logs.exists
        ? `${state.logs.fileName} · ${Fmt.formatBytes(state.logs.sizeBytes)} · 最近写入 ${Fmt.formatLocal(state.logs.updatedAtUtc)} (${Fmt.getTimeZoneLabel({ date: state.logs.updatedAtUtc })}) · 匹配 ${state.logs.matched} 条`
        : `未找到日志文件 ${state.logs.fileName || 'auto-sync.log'}（prod 开启自动调度后自动生成）`;
    }

    if (!container) return;
    const entries = Fmt.filterLogEntries(state.logs?.entries || [], {
      level: state.logLevel,
      query: state.logQuery,
      newestFirst: state.logNewestFirst,
    });
    if (!entries.length) {
      container.innerHTML = `<div class="ops-empty">${state.logs?.exists ? '当前过滤条件下暂无日志行' : '暂无日志内容'}</div>`;
      return;
    }

    container.innerHTML = entries
      .map((entry) => {
        const lvl = String(entry.level || 'RAW').toUpperCase();
        const tone =
          lvl === 'ERROR' ? 'error' : lvl === 'WARN' ? 'warn' : lvl === 'INFO' ? 'info' : 'raw';
        const ts = Fmt.formatLogEntryTime(entry);
        const msg = Fmt.localizeLogMessage(entry.message ?? entry.raw ?? '');
        return `
          <div class="ops-log-row ops-log-${tone}">
            ${ts ? `<span class="ops-log-ts">${esc(ts)}</span>` : ''}
            <span class="ops-log-lvl">${esc(lvl)}</span>
            <span class="ops-log-msg">${esc(msg)}</span>
          </div>`;
      })
      .join('');
  }

  function renderHealth() {
    const badge = $('#ops-health-badge');
    const body = $('#ops-health-body');
    const copyBtn = $('#ops-health-copy');
    if (copyBtn) copyBtn.disabled = !state.health;

    if (badge) {
      if (state.healthStatus === 0 || state.healthStatus === null) {
        badge.textContent = state.healthStatus === 0 ? '不可达' : '—';
        badge.className = `ops-badge ops-tone-${state.healthStatus === 0 ? 'error' : 'muted'}`;
      } else if (state.healthStatus >= 200 && state.healthStatus < 300) {
        const ms = typeof state.healthLatencyMs === 'number' ? ` · ${state.healthLatencyMs}ms` : '';
        badge.textContent = `HTTP ${state.healthStatus}${ms}`;
        badge.className = 'ops-badge ops-tone-ok';
      } else {
        badge.textContent = `HTTP ${state.healthStatus}`;
        badge.className = 'ops-badge ops-tone-error';
      }
    }

    if (!body) return;
    if (!state.health) {
      body.innerHTML = `<div class="ops-empty">${state.healthStatus === 0 ? '无法连接 /api/health' : '暂无健康探针响应'}</div>`;
      return;
    }
    const h = state.health;
    const db = h.db && typeof h.db === 'object' ? h.db : {};
    const pretty = JSON.stringify(h, null, 2);
    body.innerHTML = `
      <dl class="ops-kv-grid ops-kv-grid-3">
        <div>
          <dt>status</dt>
          <dd>${badgeHtml(String(h.status || '—'), h.status === 'ok' ? 'ok' : 'error')}</dd>
        </div>
        <div>
          <dt>defaultLeague</dt>
          <dd class="ops-mono">${esc(h.defaultLeague || '—')}</dd>
        </div>
        <div>
          <dt>dbReady</dt>
          <dd>${badgeHtml(h.dbReady ? 'true' : 'false', h.dbReady ? 'ok' : 'error')}</dd>
        </div>
        <div>
          <dt>schemaVersion</dt>
          <dd class="ops-mono">${esc(db.schemaVersion ?? '—')}</dd>
        </div>
        <div>
          <dt>siteDir</dt>
          <dd class="ops-mono">${esc(h.siteDir || '—')}</dd>
        </div>
        <div>
          <dt>dbPath</dt>
          <dd class="ops-mono">${esc(db.dbPath || '—')}</dd>
        </div>
      </dl>
      <details class="ops-health-raw">
        <summary>展开完整 /api/health 原始 JSON</summary>
        <pre class="ops-json-pre">${esc(pretty)}</pre>
      </details>
    `;
  }

  async function refreshAll() {
    if (!state.token || state.loading) return;
    state.loading = true;
    setGateBusy(true);
    setStatusText('正在刷新…');
    try {
      const qs = new URLSearchParams({
        lines: String(state.logLines),
      });
      if (state.logLevel !== 'ALL') qs.set('level', state.logLevel);
      if (state.logQuery.trim()) qs.set('q', state.logQuery.trim());

      const [ovRes, logRes, netRes, healthRes] = await Promise.all([
        apiFetch('/api/ops/overview?runs_limit=30'),
        apiFetch(`/api/ops/logs?${qs.toString()}`),
        apiFetch(`/api/ops/network?${buildNetworkQuery()}`).catch(() => ({
          status: 0,
          ok: false,
          data: null,
        })),
        fetchHealth(),
      ]);

      state.health = healthRes.data;
      state.healthStatus = healthRes.status;
      state.healthLatencyMs = healthRes.latencyMs;

      if (ovRes.status === 503 || logRes.status === 503 || netRes.status === 503) {
        saveToken('');
        showGate('当前服务器尚未配置 JFFL_OPS_TOKEN，监控接口已关闭（HTTP 503）。', 'error');
        return;
      }
      if (ovRes.status === 401 || logRes.status === 401 || netRes.status === 401) {
        saveToken('');
        showGate('访问口令不正确或已失效，请重新输入。', 'error');
        return;
      }
      if (!ovRes.ok || !logRes.ok) {
        const failed = !ovRes.ok ? ovRes : logRes;
        reportFailure(describeHttpFailure(failed.status, failed.data));
        return;
      }
      if (
        !ovRes.data ||
        typeof ovRes.data !== 'object' ||
        !ovRes.data.service ||
        !logRes.data ||
        typeof logRes.data !== 'object'
      ) {
        reportFailure(
          '监控接口返回格式异常（非 JSON），请确认反向代理已将 /api/ops/* 转发至后端服务。'
        );
        return;
      }

      state.overview = ovRes.data;
      state.logs = logRes.data;
      if (netRes.ok && netRes.data && typeof netRes.data === 'object') {
        state.network = netRes.data;
        state.networkError = '';
      } else {
        state.network = null;
        state.networkError =
          netRes.status > 0
            ? describeHttpFailure(netRes.status, netRes.data)
            : '网络路由监控接口暂不可达，请确认后端已更新至最新版本。';
      }
      showDashboard();
      const eyebrowEl = $('#ops-tz-eyebrow');
      if (eyebrowEl) {
        eyebrowEl.textContent = `SYSTEM OBSERVABILITY · ${Fmt.getTimeZoneDisplay({ date: state.overview?.generatedAtUtc })}`;
      }
      const runsTimeTh = $('#ops-runs-time-th');
      if (runsTimeTh) {
        runsTimeTh.textContent = `开始时间 (${Fmt.getTimeZoneLabel({ date: state.overview?.generatedAtUtc })})`;
      }
      renderActiveJob(state.overview);
      renderKpis(state.overview);
      renderScheduler(state.overview);
      renderFreshness(state.overview);
      renderHealth();
      renderRuns(state.overview);
      renderNetwork();
      renderLogs();
      setStatusText(
        `最近刷新：${Fmt.formatLocal(state.overview?.generatedAtUtc)} (${Fmt.getTimeZoneLabel({ date: state.overview?.generatedAtUtc })})`,
        'ok'
      );
    } catch (err) {
      const isTimeout = Boolean(err && typeof err === 'object' && err.name === 'AbortError');
      reportFailure(
        isTimeout
          ? '请求超时（>15s），服务器可能正忙或网络不可达，请稍后重试。'
          : '网络异常或响应解析失败，无法连接监控接口。'
      );
    } finally {
      state.loading = false;
      setGateBusy(false);
    }
  }

  function refreshNetworkOnly() {
    if (!state.token) return;
    apiFetch(`/api/ops/network?${buildNetworkQuery()}`)
      .then((res) => {
        if (res.status === 401 || res.status === 503) {
          saveToken('');
          showGate(
            res.status === 503 ? '监控接口未启用（HTTP 503）。' : '口令失效，请重新输入。',
            'error'
          );
          return;
        }
        if (res.ok && res.data && typeof res.data === 'object') {
          state.network = res.data;
          state.networkError = '';
        } else {
          state.networkError = describeHttpFailure(res.status, res.data);
        }
        renderNetwork();
      })
      .catch(() => {
        state.networkError = '网络路由监控接口暂不可达。';
        renderNetwork();
      });
  }

  function refreshLogsOnly() {
    if (!state.token) return;
    const qs = new URLSearchParams({ lines: String(state.logLines) });
    if (state.logLevel !== 'ALL') qs.set('level', state.logLevel);
    if (state.logQuery.trim()) qs.set('q', state.logQuery.trim());
    apiFetch(`/api/ops/logs?${qs.toString()}`)
      .then((res) => {
        if (res.status === 401 || res.status === 503) {
          saveToken('');
          showGate(
            res.status === 503 ? '监控接口未启用（HTTP 503）。' : '口令失效，请重新输入。',
            'error'
          );
          return;
        }
        if (res.ok) {
          state.logs = res.data;
          renderLogs();
        }
      })
      .catch(() => {});
  }

  function startAutoRefresh() {
    stopAutoRefresh();
    if (!state.token || state.refreshSec <= 0) return;
    state.refreshTimer = setInterval(() => {
      if (!document.hidden && state.token) {
        void refreshAll();
      }
    }, state.refreshSec * 1000);
  }

  function stopAutoRefresh() {
    if (state.refreshTimer !== null) {
      clearInterval(state.refreshTimer);
      state.refreshTimer = null;
    }
  }

  function startLiveClock() {
    if (state.tickTimer !== null) return;
    state.tickTimer = setInterval(() => {
      const now = Date.now();
      document.querySelectorAll('[data-live-countdown]').forEach((el) => {
        const target = el.getAttribute('data-live-countdown');
        el.textContent = target ? Fmt.formatCountdown(target, now) : '—';
      });
      document.querySelectorAll('[data-live-relative]').forEach((el) => {
        const ts = el.getAttribute('data-live-relative');
        el.textContent = ts ? Fmt.formatRelativeTime(ts, now) : '—';
      });
    }, 1000);
  }

  function bindEvents() {
    const form = $('#ops-auth-form');
    const tokenInput = $('#ops-token-input');
    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (state.loading) return;
      const val = String(tokenInput?.value || '').trim();
      if (!val) {
        showGate('请输入访问口令。', 'error');
        return;
      }
      saveToken(val);
      if (tokenInput) tokenInput.value = '';
      await refreshAll();
      if (state.token) startAutoRefresh();
    });

    $('#ops-logout-btn')?.addEventListener('click', () => {
      saveToken('');
      state.overview = null;
      state.logs = null;
      state.network = null;
      state.networkError = '';
      state.health = null;
      state.healthStatus = null;
      state.healthLatencyMs = null;
      showGate('已锁定并清除当前会话口令。', '');
    });

    $('#ops-health-copy')?.addEventListener('click', async (e) => {
      if (!state.health) return;
      const btn = e.currentTarget;
      const ok = await copyText(JSON.stringify(state.health, null, 2));
      if (btn) {
        const orig = btn.textContent;
        btn.textContent = ok ? '已复制' : '复制失败';
        setTimeout(() => {
          btn.textContent = orig;
        }, 1400);
      }
    });

    $('#ops-refresh-btn')?.addEventListener('click', () => {
      void refreshAll();
    });

    $('#ops-runs-league')?.addEventListener('change', (e) => {
      state.runLeague = e.target.value || 'ALL';
      renderRuns(state.overview);
    });

    $('#ops-runs-failed')?.addEventListener('change', (e) => {
      state.runFailedOnly = Boolean(e.target.checked);
      renderRuns(state.overview);
    });

    document.querySelectorAll('[data-net-view]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.netView = btn.getAttribute('data-net-view') || 'summary';
        renderNetwork();
      });
    });

    $('#ops-net-hours')?.addEventListener('change', (e) => {
      state.netHours = Number(e.target.value) || 24;
      refreshNetworkOnly();
    });

    $('#ops-net-host')?.addEventListener('change', (e) => {
      state.netHost = e.target.value || 'ALL';
      refreshNetworkOnly();
    });

    $('#ops-net-failed')?.addEventListener('change', (e) => {
      state.netFailedOnly = Boolean(e.target.checked);
      refreshNetworkOnly();
    });

    $('#ops-net-switched')?.addEventListener('change', (e) => {
      state.netSwitchedOnly = Boolean(e.target.checked);
      refreshNetworkOnly();
    });

    document.querySelectorAll('[data-log-level]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.logLevel = btn.getAttribute('data-log-level') || 'ALL';
        refreshLogsOnly();
      });
    });

    $('#ops-log-search')?.addEventListener(
      'input',
      debounce((e) => {
        state.logQuery = String(e.target.value || '');
        refreshLogsOnly();
      }, 220)
    );

    $('#ops-log-lines')?.addEventListener('change', (e) => {
      state.logLines = Number(e.target.value) || 200;
      refreshLogsOnly();
    });

    $('#ops-log-order')?.addEventListener('click', (e) => {
      state.logNewestFirst = !state.logNewestFirst;
      e.target.textContent = state.logNewestFirst ? '最新在前' : '时间正序';
      renderLogs();
    });

    $('#ops-refresh-interval')?.addEventListener('change', (e) => {
      state.refreshSec = Number(e.target.value) || 0;
      startAutoRefresh();
    });

    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && state.token) {
        void refreshAll();
      }
    });
  }

  function init() {
    if (typeof document === 'undefined' || !$('#ops-root')) return;
    bindEvents();
    startLiveClock();
    const existing = loadToken();
    if (existing) {
      state.token = existing;
      void refreshAll().then(() => {
        if (state.token) startAutoRefresh();
      });
    } else {
      showGate();
    }
  }

  const api = { init, refreshAll };
  root.JFFLOpsApp = api;
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
