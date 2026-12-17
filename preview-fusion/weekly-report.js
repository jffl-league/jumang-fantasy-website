/* Small allowlisted Markdown renderer for the friend's actual formatter output. */
(function (root) {
  'use strict';
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  function inline(raw, logos = {}) {
    const re =
      /!\[([^\]\n]*)\]\(((?:https:\/\/|assets\/)[^\s)]+)\)|\*\*([^*\n]+)\*\*|`([^`\n]+)`|<br\s*\/?>|<span\s+style=['"]([^'"]*)['"]>([\s\S]*?)<\/span>/gi;
    let out = '',
      pos = 0,
      m;
    while ((m = re.exec(raw))) {
      out += esc(raw.slice(pos, m.index));
      pos = re.lastIndex;
      if (m[1] !== undefined) {
        const src = String(m[2] || ''),
          base = typeof document !== 'undefined' ? document.baseURI : 'http://localhost/';
        let url;
        try {
          url = new URL(src, base);
        } catch {}
        const local = /^assets\/[A-Za-z0-9_./-]+$/.test(src) ? src : logos[m[1]];
        out +=
          local && /^assets\/[A-Za-z0-9_./-]+$/.test(local)
            ? `<img loading="lazy" src="${esc(local)}" alt="${esc(m[1])}" width="24" height="24">`
            : url && url.protocol === 'https:' && !url.username && !url.password
              ? `<img loading="lazy" referrerpolicy="no-referrer" src="${esc(url.href)}" alt="${esc(m[1])}" width="24" height="24">`
              : esc(m[1]);
      } else if (m[3] !== undefined) out += '<strong>' + esc(m[3]) + '</strong>';
      else if (m[4] !== undefined) out += '<code>' + esc(m[4]) + '</code>';
      else if (m[5] !== undefined) {
        const color = /color\s*:\s*(#[a-f0-9]{6})/i.exec(m[5])?.[1]?.toLowerCase(),
          tone = ['#4ade80', '#10b981', '#6ee7b7'].includes(color)
            ? 'positive'
            : ['#f87171', '#f43f5e', '#fda4af'].includes(color)
              ? 'negative'
              : ['#fbbf24', '#f59e0b'].includes(color)
                ? 'amber'
                : 'muted';
        out += `<span class="weekly-${tone}">${inline(m[6], logos)}</span>`;
      } else out += '<br>';
    }
    return out + esc(raw.slice(pos));
  }
  function render(markdown, logos = {}) {
    const lines = String(markdown)
      .replace(/<!--\s*POSTER_CUT_OFF\s*-->/g, '')
      .split(/\r?\n/);
    let out = '',
      i = 0;
    const cells = (s) =>
      s
        .trim()
        .replace(/^\||\|$/g, '')
        .split('|')
        .map((x) => x.trim());
    while (i < lines.length) {
      const line = lines[i].trim();
      if (!line) {
        i++;
        continue;
      }
      if (line.startsWith('|') && /^\|[\s:|-]+\|$/.test(lines[i + 1]?.trim() || '')) {
        const h = cells(line);
        i += 2;
        out +=
          '<div class="weekly-table-scroll" tabindex="0"><table><thead><tr>' +
          h.map((c) => '<th scope="col">' + inline(c, logos) + '</th>').join('') +
          '</tr></thead><tbody>';
        while (i < lines.length && lines[i].trim().startsWith('|')) {
          out +=
            '<tr>' +
            cells(lines[i++])
              .map((c) => '<td>' + inline(c, logos) + '</td>')
              .join('') +
            '</tr>';
        }
        out += '</tbody></table></div>';
        continue;
      }
      const heading = /^(#{1,6})\s+(.*)$/.exec(line);
      if (heading) {
        const level = Math.min(5, heading[1].length + 1);
        out += `<h${level}>${inline(heading[2].replace(/^\d+\.\s*/, ''), logos)}</h${level}>`;
      } else if (line.startsWith('>'))
        out += '<blockquote>' + inline(line.slice(1).trim(), logos) + '</blockquote>';
      else if (/^[-*_]{3,}$/.test(line)) out += '<hr>';
      else out += '<p>' + inline(line, logos) + '</p>';
      i++;
    }
    return out;
  }
  function valid(p, s, w) {
    return (
      p &&
      p.season === s &&
      p.week === w &&
      typeof p.markdown === 'string' &&
      p.markdown.length <= 300000 &&
      typeof p.source === 'string' &&
      Number.isFinite(Date.parse(p.sourceAsOf)) &&
      Number.isFinite(Date.parse(p.computedAt))
    );
  }
  async function getReport(season, week) {
    const reg = root.JFFLLeagueRegistry;
    const active = reg?.getActive?.();
    const reportUrl = reg?.dataUrl
      ? reg.dataUrl(active, 'friend-report.json')
      : 'data/friend-report.json';
    const edgeApi = Boolean(root.JFFL_ENABLE_EDGE_API);
    const urls =
      edgeApi && (!active || active.dataDir === 'data')
        ? [`/api/report?season=${season}&week=${week}`, reportUrl]
        : [reportUrl];
    for (const url of urls) {
      const ctl = new AbortController(),
        timer = setTimeout(() => ctl.abort(), 4000);
      try {
        const r = await fetch(url, { cache: 'no-cache', signal: ctl.signal });
        if (!r.ok) continue;
        const p = await r.json();
        if (valid(p, season, week)) return p;
      } catch {
      } finally {
        clearTimeout(timer);
      }
    }
    return null;
  }
  function sliceSection(markdown, fromPrefix, toPrefix) {
    const lines = String(markdown || '').split(/\r?\n/);
    let start = -1,
      end = lines.length;
    for (let i = 0; i < lines.length; i++) {
      const t = lines[i].trim();
      if (start < 0 && t.startsWith(fromPrefix)) start = i;
      else if (start >= 0 && toPrefix && t.startsWith(toPrefix)) {
        end = i;
        break;
      }
    }
    if (start < 0) return '';
    return lines.slice(start, end).join('\n');
  }
  function buildLogos(data) {
    const logos = {};
    for (const t of data.teams) {
      if (t.abbrev) logos[t.abbrev] = t.logo;
      for (const m of t.managers || []) if (m.nickname) logos[m.nickname] = t.logo;
    }
    return logos;
  }
  async function init(data, _stamp) {
    const parent = document.getElementById('fusion-report');
    if (!parent) return;
    let report = null;
    const logos = buildLogos(data);
    const placeCredit = () => {
      const host = document.getElementById('red-black-host');
      if (!host || !host.parentElement) return;
      let el = document.getElementById('credit-line');
      if (!el) {
        el = document.createElement('p');
        el.id = 'credit-line';
        el.className = 'credit-note';
        host.parentElement.insertBefore(el, host.nextSibling);
      }
      el.innerHTML =
        '本页面战报数据计算模型及核心算法由联盟成员<span class="credit-author">颜色的天空</span>开发并提供，特此致谢。';
    };
    const WAIT_RB =
      '本周比赛尚未开始。比赛结束后并完成数据同步后，这里会自动加载首发球员红黑榜数据。';
    const buildRedBlack = () => {
      const host = document.getElementById('red-black-host');
      if (!host) return;
      // 保留区块空间：没有匹配周次的战报时也显示占位说明，不载入任何数据。
      const md = report ? sliceSection(report.markdown, '## 3.', '## 4.') : '';
      if (!md) {
        host.innerHTML = `<div class="report-subhead"><h3>本周首发红黑榜</h3><span>等待比赛与数据同步</span></div><div class="weekly-markdown"><p class="report-muted">${WAIT_RB}</p></div>`;
        host.hidden = false;
        placeCredit();
        return;
      }
      host.innerHTML = `<div class="report-subhead"><h3>本周首发红黑榜</h3><span>等待比赛与数据同步</span></div><div class="weekly-markdown">${render(md, logos)}</div>`;
      host.hidden = false;
      placeCredit();
      host.querySelectorAll('img').forEach((img) => {
        img.addEventListener('error', () => {
          img.hidden = true;
        });
      });
    };
    const reportReady = () => {
      buildRedBlack();
    };
    const p = await getReport(data.season, data.week);
    report = p;
    reportReady(); // 无战报时也渲染占位说明，保证区块空间不被移除
    const s = document.getElementById('friend-report-status');
    if (s && report) s.textContent = '原版程序周报已接入';
  }
  root.JFFLWeekly = { inline, render, valid, init };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLWeekly;
})(typeof globalThis !== 'undefined' ? globalThis : this);
