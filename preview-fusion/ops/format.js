/* Pure formatting and filtering helpers for the hidden JFFL /ops/ read-only monitor. */
(function (root) {
  'use strict';

  function parseTimestampMs(isoStr) {
    if (!isoStr || typeof isoStr !== 'string') return NaN;
    const ms = Date.parse(isoStr);
    return Number.isFinite(ms) ? ms : NaN;
  }

  function formatInZone(ms, timeZone, includeTz = false) {
    if (root.JFFLUtils?.formatLocalStamp) {
      return root.JFFLUtils.formatLocalStamp(ms, {
        timeZone,
        seconds: true,
        includeTz,
        fallback: '—',
      });
    }
    const d = new Date(ms);
    if (Number.isNaN(d.getTime())) return '—';
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(d);
    const map = {};
    for (const part of parts) {
      if (part.type !== 'literal') map[part.type] = part.value;
    }
    const hh = map.hour === '24' ? '00' : (map.hour || '00').padStart(2, '0');
    const base = `${map.year}/${(map.month || '01').padStart(2, '0')}/${(map.day || '01').padStart(2, '0')} ${hh}:${(map.minute || '00').padStart(2, '0')}:${(map.second || '00').padStart(2, '0')}`;
    if (!includeTz) return base;
    const asUtc = Date.UTC(
      Number(map.year),
      Number(map.month) - 1,
      Number(map.day),
      Number(hh),
      Number(map.minute),
      Number(map.second)
    );
    const realUtc = Date.UTC(
      d.getUTCFullYear(),
      d.getUTCMonth(),
      d.getUTCDate(),
      d.getUTCHours(),
      d.getUTCMinutes(),
      d.getUTCSeconds()
    );
    const diffMin = Math.round((asUtc - realUtc) / 60000);
    if (diffMin === 0) return `${base} UTC`;
    const sign = diffMin > 0 ? '+' : '-';
    const absMin = Math.abs(diffMin);
    const oh = Math.floor(absMin / 60);
    const om = absMin % 60;
    return `${base} UTC${sign}${oh}${om ? ':' + String(om).padStart(2, '0') : ''}`;
  }

  function resolveOpsTimeZone(explicitTz) {
    if (root.JFFLUtils?.resolveTimeZone) return root.JFFLUtils.resolveTimeZone(explicitTz);
    try {
      return explicitTz || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai';
    } catch {
      return 'Asia/Shanghai';
    }
  }

  function getTimeZoneLabel(opts = {}) {
    if (root.JFFLUtils?.tzLabel) return root.JFFLUtils.tzLabel(opts.date, opts.timeZone);
    const tz = resolveOpsTimeZone(opts.timeZone);
    const ms = opts.date ? parseTimestampMs(opts.date) : Date.now();
    const formatted = formatInZone(Number.isFinite(ms) ? ms : Date.now(), tz, true);
    const parts = formatted.split(' ');
    return parts.length >= 3 ? parts[2] : '本地时间';
  }

  function getTimeZoneDisplay(opts = {}) {
    if (root.JFFLUtils?.tzDisplay) return root.JFFLUtils.tzDisplay(opts.date, opts.timeZone);
    const tz = resolveOpsTimeZone(opts.timeZone);
    const label = getTimeZoneLabel(opts);
    return tz === 'UTC' || tz === 'Etc/UTC' ? 'UTC' : `${tz} (${label})`;
  }

  function formatBjt(isoStr) {
    const ms = parseTimestampMs(isoStr);
    if (!Number.isFinite(ms)) return '—';
    return formatInZone(ms, 'Asia/Shanghai', false);
  }

  function formatLocal(isoStr, opts = {}) {
    const ms = parseTimestampMs(isoStr);
    if (!Number.isFinite(ms)) return '—';
    const tz = resolveOpsTimeZone(opts.timeZone);
    return formatInZone(ms, tz, Boolean(opts.includeTz));
  }

  function formatLogEntryTime(entry, opts = {}) {
    if (!entry || typeof entry !== 'object') return '';
    if (entry.utc && Number.isFinite(parseTimestampMs(entry.utc))) {
      return formatLocal(entry.utc, opts);
    }
    if (entry.bjt && typeof entry.bjt === 'string') {
      const m = entry.bjt.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2}:\d{2})/);
      if (m) {
        return formatLocal(`${m[1]}-${m[2]}-${m[3]}T${m[4]}+08:00`, opts);
      }
      return entry.bjt;
    }
    return '';
  }

  const ISO_UTC_RE = /\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\b/g;

  function localizeLogMessage(text, opts = {}) {
    if (typeof text !== 'string' || !text) return '';
    const tz = resolveOpsTimeZone(opts.timeZone);
    return text.replace(ISO_UTC_RE, (match) => {
      const ms = parseTimestampMs(match);
      if (!Number.isFinite(ms)) return match;
      return formatInZone(ms, tz, true);
    });
  }

  function formatRelativeTime(isoStr, nowMs = Date.now()) {
    const ms = parseTimestampMs(isoStr);
    if (!Number.isFinite(ms)) return '—';
    const diffSec = Math.round((nowMs - ms) / 1000);
    if (diffSec < -5) return formatCountdown(isoStr, nowMs);
    if (diffSec < 45) return '刚刚';
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
    return `${Math.floor(diffSec / 86400)} 天前`;
  }

  function formatCountdown(targetIso, nowMs = Date.now()) {
    const ms = parseTimestampMs(targetIso);
    if (!Number.isFinite(ms)) return '—';
    const diffSec = Math.floor((ms - nowMs) / 1000);
    if (diffSec <= 0) return '已到达检查时间';
    const days = Math.floor(diffSec / 86400);
    const hours = Math.floor((diffSec % 86400) / 3600);
    const minutes = Math.floor((diffSec % 3600) / 60);
    const seconds = diffSec % 60;
    const pad = (n) => String(n).padStart(2, '0');
    if (days > 0) return `${days} 天 ${hours} 小时 ${pad(minutes)} 分后`;
    if (hours > 0) return `${hours} 小时 ${pad(minutes)} 分 ${pad(seconds)} 秒后`;
    if (minutes > 0) return `${minutes} 分 ${pad(seconds)} 秒后`;
    return `${seconds} 秒后`;
  }

  function formatBytes(bytes) {
    if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '—';
    if (bytes === 0) return '0 B';
    if (bytes < 1024) return `${Math.round(bytes)} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function formatDuration(sec) {
    if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '—';
    if (sec < 60) return `${sec.toFixed(1)}s`;
    if (sec < 3600) {
      const m = Math.floor(sec / 60);
      const s = Math.round(sec % 60);
      return `${m}m ${String(s).padStart(2, '0')}s`;
    }
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return `${h}h ${String(m).padStart(2, '0')}m`;
  }

  function describePhase(phase, paused, enabled) {
    if (paused) {
      return {
        label: '已人工暂停',
        tone: 'warn',
        hint: '检测到服务器暂停开关文件，后台自动探测与同步已静默跳过',
      };
    }
    if (!enabled && (!phase || phase === 'disabled')) {
      return {
        label: '当前实例未启用调度',
        tone: 'muted',
        hint: '本进程仅负责托管与读取数据，自动同步通常由 prod 实例运行',
      };
    }
    switch (String(phase || 'idle')) {
      case 'startup_grace':
        return {
          label: '启动宽限期',
          tone: 'muted',
          hint: '进程刚启动，等待随机抖动窗口结束后开始探测',
        };
      case 'waiting_window':
        return {
          label: '等待探测窗口',
          tone: 'ok',
          hint: '已按赛程排定下次轻量探针时间',
        };
      case 'probing':
        return {
          label: '正在探测上游',
          tone: 'ok',
          hint: '正在检查 nflverse 上游 PBP 数据是否已更新',
        };
      case 'syncing':
        return {
          label: '正在执行同步',
          tone: 'warn',
          hint: '后台正在拉取 ESPN 赛况、刷新图鉴与长图并写入数据库',
        };
      case 'retry_scheduled':
        return {
          label: '等待退避复查',
          tone: 'warn',
          hint: '上游暂未就绪或上一轮异常，将在退避时间后重试探测',
        };
      case 'synced':
        return {
          label: '本轮已同步完成',
          tone: 'ok',
          hint: '最近一个比赛日已随上游更新完成同步并写入数据库',
        };
      case 'week_opened':
        return {
          label: '已完成开新周刷新',
          tone: 'ok',
          hint: '周四开新周轻量刷新已完成，继续等待后续赛程',
        };
      case 'week_rollover':
        return {
          label: '已完成周二翻周收官',
          tone: 'ok',
          hint: '美东周二 03:25–03:50 ET 翻周后已完成收官同步并放出下周赛程（未结算时自动延后复查）',
        };
      case 'atlas_syncing':
        return {
          label: '正在预热图鉴缓存',
          tone: 'warn',
          hint: '正在后台更新 nflverse 全表缓存并增量构建球员图鉴',
        };
      case 'atlas_synced':
        return {
          label: '已完成图鉴缓存预热',
          tone: 'ok',
          hint: '凌晨低谷期图鉴与缓存预热已完成，不触碰 ESPN 登录凭据',
        };
      case 'stat_correction_synced':
        return {
          label: '已完成周四勘误补跑',
          tone: 'ok',
          hint: '已吸收美东周四 05:00 ET 官方 Stat Corrections 终稿（图鉴 + 上周 PBP 快照）',
        };
      case 'cooldown_rate_limit':
        return {
          label: '限流冷却中',
          tone: 'error',
          hint: '上游返回限流或拒绝，已自动进入冷却保护窗口',
        };
      case 'cooldown_auth_hold':
        return {
          label: '凭据失效暂停',
          tone: 'error',
          hint: '登录凭据已失效，更新服务器凭据配置后自动恢复',
        };
      case 'exhausted':
        return {
          label: '今日重试已耗尽',
          tone: 'warn',
          hint: '达到单日最大探针重试次数，等待后续比赛日',
        };
      case 'idle_no_schedule':
        return {
          label: '无赛程数据',
          tone: 'warn',
          hint: '未从 games.parquet 读取到有效赛程，调度器保持待机',
        };
      case 'paused':
        return {
          label: '已人工暂停',
          tone: 'warn',
          hint: '后台自动探测与同步已暂停',
        };
      case 'idle':
        return {
          label: '空闲待机',
          tone: 'ok',
          hint: '暂无待同步比赛日，调度线程正常运行中',
        };
      default:
        return {
          label: String(phase || '未知状态'),
          tone: 'muted',
          hint: '当前调度器运行状态',
        };
    }
  }

  function describeRunStatus(status, exitCode) {
    const st = String(status || 'UNKNOWN').toUpperCase();
    const rc = typeof exitCode === 'number' ? exitCode : 0;
    if (st === 'DRY_RUN') return { label: '演练', tone: 'muted' };
    if (st === 'SKIP_OUTSIDE_WINDOW' || st === 'SKIPPED') return { label: '跳过', tone: 'muted' };
    if (st === 'BUSY_LOCKED') return { label: '互斥跳过', tone: 'warn' };
    if (rc !== 0 || st.includes('FAIL') || st.includes('ERROR') || st.includes('EXPIRED')) {
      return { label: st, tone: 'error' };
    }
    if (st.includes('WARN') || st.includes('PARTIAL')) {
      return { label: st, tone: 'warn' };
    }
    if (st === 'SYNCED' || st === 'OK') return { label: '成功', tone: 'ok' };
    if (st === 'NO_CHANGE') return { label: '无变化', tone: 'ok' };
    return { label: st, tone: 'muted' };
  }

  function filterLogEntries(entries, options = {}) {
    const list = Array.isArray(entries) ? entries : [];
    const level = String(options.level || 'ALL')
      .trim()
      .toUpperCase();
    const query = String(options.query || '')
      .trim()
      .toLowerCase();
    const newestFirst = options.newestFirst !== false;

    const filtered = list.filter((entry) => {
      if (!entry) return false;
      if (level && level !== 'ALL' && String(entry.level || '').toUpperCase() !== level) {
        return false;
      }
      if (
        query &&
        !String(entry.raw || entry.message || '')
          .toLowerCase()
          .includes(query)
      ) {
        return false;
      }
      return true;
    });
    return newestFirst ? filtered.slice().reverse() : filtered;
  }

  const api = {
    parseTimestampMs,
    formatBjt,
    formatLocal,
    getTimeZoneLabel,
    getTimeZoneDisplay,
    formatLogEntryTime,
    localizeLogMessage,
    formatRelativeTime,
    formatCountdown,
    formatBytes,
    formatDuration,
    describePhase,
    describeRunStatus,
    filterLogEntries,
  };
  root.JFFLOpsFormat = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
