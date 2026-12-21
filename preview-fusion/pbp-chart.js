/* Independently authenticated static PBP snapshot loader, verifier, and pointer controller. */
(function (root) {
  'use strict';

  const legacy =
    root.JFFLPbpLegacy || (typeof require === 'function' ? require('./pbp-legacy.js') : null);
  const svgMod =
    root.JFFLPbpSvg || (typeof require === 'function' ? require('./pbp-svg.js') : null);

  const finite = (v) => typeof v === 'number' && Number.isFinite(v);
  let enabled = false,
    snapshot = { matchups: [] },
    pending = null,
    accepted = null,
    activeDir = 'data';
  const dirCache = {};
  const adaptedCurveCache = new WeakMap();
  let resolveLeague;
  let leagueReady = new Promise((resolve) => {
    resolveLeague = resolve;
  });

  function reset() {
    snapshot = { matchups: [] };
    pending = null;
    accepted = null;
    leagueReady = new Promise((resolve) => {
      resolveLeague = resolve;
    });
  }

  function validManifest(m) {
    return (
      m &&
      m.schemaVersion === 1 &&
      Number.isInteger(m.season) &&
      Number.isInteger(m.week) &&
      m.week > 0 &&
      typeof m.snapshotFile === 'string' &&
      /^[A-Za-z0-9][A-Za-z0-9._-]*\.json$/.test(m.snapshotFile) &&
      !m.snapshotFile.includes('..') &&
      typeof m.snapshotSha256 === 'string' &&
      /^[a-f0-9]{64}$/i.test(m.snapshotSha256) &&
      Array.isArray(m.allowedIds) &&
      m.allowedIds.every(Number.isInteger) &&
      new Set(m.allowedIds).size === m.allowedIds.length &&
      (m.eventLabel === undefined || typeof m.eventLabel === 'string')
    );
  }

  function pageReady(signal) {
    return new Promise((resolve, reject) => {
      const abort = () => reject(new DOMException('Timed out', 'AbortError'));
      if (signal.aborted) {
        abort();
        return;
      }
      signal.addEventListener('abort', abort, { once: true });
      leagueReady.then((data) => {
        signal.removeEventListener('abort', abort);
        resolve(data);
      });
    });
  }

  function valid(c) {
    return (
      c &&
      typeof c.calibration?.note === 'string' &&
      Array.isArray(c.points) &&
      c.points.length >= 2 &&
      c.points.every(
        (p, i) =>
          p &&
          ['t', 'homeProb', 'awayProb', 'homeScore', 'awayScore', 'sigma'].every((k) =>
            finite(p[k])
          ) &&
          p.t >= 0 &&
          p.homeProb >= 0 &&
          p.homeProb <= 1 &&
          p.awayProb >= 0 &&
          p.awayProb <= 1 &&
          Math.abs(p.homeProb + p.awayProb - 1) < 0.00001 &&
          (!i || p.t >= c.points[i - 1].t)
      )
    );
  }

  async function loadSnapshot(opts) {
    enabled = true;
    const regActive = root.JFFLLeagueRegistry?.getActive?.();
    const dataDir = String((opts && opts.dataDir) || regActive?.dataDir || 'data').replace(
      /^\/+|\/+$/g,
      ''
    );
    if (dataDir !== activeDir) {
      activeDir = dataDir;
      reset();
    }
    if (dirCache[dataDir]) {
      snapshot = dirCache[dataDir].snapshot;
      accepted = dirCache[dataDir].accepted;
      return Promise.resolve();
    }
    if (pending) return pending;
    pending = (async () => {
      const ctl = new AbortController(),
        timer = setTimeout(() => ctl.abort(), 90000);
      try {
        const mr = await fetch(`${dataDir}/pbp-manifest.json`, {
          cache: 'no-cache',
          signal: ctl.signal,
        });
        if (!mr.ok) return;
        const manifest = await mr.json();
        if (!validManifest(manifest)) return;
        const page = await pageReady(ctl.signal);
        if (manifest.season !== page.season || manifest.week !== page.week) {
          console.warn('PBP_WEEK_MISMATCH: manifest disabled');
          return;
        }
        const r = await fetch(`${dataDir}/${manifest.snapshotFile}`, {
          cache: 'no-cache',
          signal: ctl.signal,
        });
        if (!r.ok) return;
        const bytes = await r.arrayBuffer();
        const digest = root.JFFLUtils?.digestSha256Hex
          ? await root.JFFLUtils.digestSha256Hex(bytes)
          : null;
        if (!digest) {
          console.error('PBP_HASH_UNAVAILABLE: static curve disabled');
          return;
        }
        if (digest !== manifest.snapshotSha256.toLowerCase()) {
          console.error('PBP_HASH_MISMATCH: static curve disabled');
          return;
        }
        const data = JSON.parse(new TextDecoder().decode(bytes));
        if (data.schemaVersion !== 1 || !Array.isArray(data.matchups)) return;
        if (data.season !== manifest.season || data.week !== manifest.week) {
          console.warn('PBP_WEEK_MISMATCH: snapshot disabled');
          return;
        }
        const snapIds = new Set(data.matchups.map((m) => m && m.id));
        if (!manifest.allowedIds.every((id) => snapIds.has(id))) return;
        const ALLOWED = new Set(manifest.allowedIds);
        snapshot = data;
        accepted = { manifest, ALLOWED };
        dirCache[dataDir] = { snapshot, accepted };
      } catch {
        /* Network, timeout and JSON failure are optional-data failures. */
      } finally {
        clearTimeout(timer);
      }
    })();
    return pending;
  }

  function displayMatch(match, data) {
    if (!enabled) return match;
    const view = { ...match };
    delete view.pbpCurve;
    if (
      !accepted?.ALLOWED.has(match.id) ||
      snapshot.season !== data.season ||
      snapshot.week !== data.week
    )
      return view;
    const entry = snapshot.matchups.find((m) => m.id === match.id);
    if (!entry) return view;
    if (
      entry.homeTeamId !== match.sides.home?.teamId ||
      entry.awayTeamId !== match.sides.away?.teamId
    ) {
      console.warn('PBP_TEAM_MISMATCH: ' + match.id);
      return view;
    }
    if (!valid(entry.pbpCurve)) return view;
    let adapted = adaptedCurveCache.get(entry);
    if (!adapted) {
      adapted = {
        ...entry.pbpCurve,
        _verifiedStatic: true,
        points: entry.pbpCurve.points.map((p) => ({ ...p, isKeyPlay: false })),
      };
      adaptedCurveCache.set(entry, adapted);
    }
    view.pbpCurve = adapted;
    view._staticPbp = true;
    view._pbpHome = data.teams.find((t) => t.id === entry.homeTeamId);
    view._pbpAway = data.teams.find((t) => t.id === entry.awayTeamId);
    return view;
  }

  function displayData(data) {
    resolveLeague(data);
    return enabled ? { ...data, matchups: data.matchups.map((m) => displayMatch(m, data)) } : data;
  }

  function render(match, stamp) {
    if (!enabled) return legacy.render(match, stamp);
    const c = match.pbpCurve;
    if (!match._staticPbp || !accepted?.ALLOWED.has(match.id) || !valid(c)) return '';
    return svgMod.renderSvg(match, stamp, { eventLabel: accepted.manifest.eventLabel });
  }

  function nearestPointIndex(points, t) {
    if (!Array.isArray(points) || points.length <= 1) return 0;
    if (t <= points[0].t) return 0;
    const last = points.length - 1;
    if (t >= points[last].t) return last;
    let lo = 0,
      hi = last;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (points[mid].t < t) lo = mid + 1;
      else hi = mid;
    }
    if (lo === 0) return 0;
    return Math.abs(points[lo].t - t) <= Math.abs(points[lo - 1].t - t) ? lo : lo - 1;
  }

  function bind(section, curve) {
    const points = curve.points,
      svg = section.querySelector('[data-pbp-svg]'),
      scrollWrap = section.querySelector('.pbpx-scroll'),
      cursor = section.querySelector('[data-pbp-cursor]'),
      ring = section.querySelector('[data-pbp-ring]');
    const dataMax = Number(section.dataset.pbpMax),
      PL = Number(section.dataset.pbpPl),
      PR = Number(section.dataset.pbpPr);
    const xOf = (t) => PL + Math.max(0, Math.min(1, t / dataMax)) * (PR - PL);
    let selected = points.length - 1;
    let cachedRect = null;
    let moveRaf = null;
    let pendingClientX = 0;

    function select(i) {
      selected = Math.max(0, Math.min(points.length - 1, i));
      const p = points[selected],
        x = xOf(p.t);
      if (cursor) {
        cursor.setAttribute('x1', x);
        cursor.setAttribute('x2', x);
      }
      if (ring) {
        ring.setAttribute('cx', x);
        ring.setAttribute('cy', 30 + 180 * (1 - p.awayProb));
      }
    }

    function readRect() {
      if (!cachedRect || cachedRect.width <= 0) {
        cachedRect = svg.getBoundingClientRect();
      }
      return cachedRect;
    }

    function pointAtClientX(clientX) {
      const r = readRect();
      if (!r || r.width <= 0) return;
      const vx = ((clientX - r.left) / r.width) * 1160;
      const t = Math.max(0, Math.min(1, (vx - PL) / (PR - PL))) * dataMax;
      select(nearestPointIndex(points, t));
    }

    const circles = [...section.querySelectorAll('svg circle.pbpx-ev[data-pbp-ev]')];
    const items = [...section.querySelectorAll('.pbpx-events > li[data-pbp-ev]')];

    function clearActive() {
      for (const c of circles) c.classList.remove('sel');
      for (const li of items) {
        li.classList.remove('sel');
        const n = li.querySelector('.pbpx-evnum');
        if (n) n.classList.remove('sel');
      }
    }

    function focusEvent(n) {
      const idx = Number(n) - 1,
        c = circles[idx];
      if (!c) return;
      clearActive();
      c.classList.add('sel');
      const li = items[idx];
      if (li) {
        li.classList.add('sel');
        const badge = li.querySelector('.pbpx-evnum');
        if (badge) badge.classList.add('sel');
      }
      const cx = Number(c.getAttribute('cx')),
        cy = Number(c.getAttribute('cy'));
      if (cursor) {
        cursor.setAttribute('x1', cx);
        cursor.setAttribute('x2', cx);
      }
      if (ring) {
        ring.setAttribute('cx', cx);
        ring.setAttribute('cy', cy);
      }
    }

    items.forEach((li, i) => {
      li.addEventListener('click', () => focusEvent(i + 1));
      li.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          focusEvent(i + 1);
        }
      });
    });
    circles.forEach((c, i) =>
      c.addEventListener('click', (e) => {
        e.stopPropagation();
        focusEvent(i + 1);
      })
    );
    svg.addEventListener('pointerenter', () => {
      cachedRect = svg.getBoundingClientRect();
    });
    if (scrollWrap) {
      scrollWrap.addEventListener(
        'scroll',
        () => {
          cachedRect = null;
        },
        { passive: true }
      );
    }
    svg.addEventListener('pointermove', (e) => {
      if (e.pointerType === 'touch') return;
      pendingClientX = e.clientX;
      if (moveRaf !== null) return;
      moveRaf = requestAnimationFrame(() => {
        moveRaf = null;
        pointAtClientX(pendingClientX);
      });
    });
    svg.addEventListener('click', (e) => {
      cachedRect = svg.getBoundingClientRect();
      pointAtClientX(e.clientX);
    });
    select(selected);
  }

  function decorate(container, match, stamp) {
    if (!enabled) return legacy.decorate(container, match, stamp);
    const html = render(match, stamp);
    if (!html) return false;
    const anchor =
      container.querySelector('.section-note') ||
      container.querySelector('.detail-score') ||
      container.firstElementChild;
    if (!anchor) return false;
    anchor.insertAdjacentHTML('afterend', html);
    bind(anchor.nextElementSibling, match.pbpCurve);
    return true;
  }

  function placeholder() {
    return `<section class="friend-only pbpx pbp-placeholder" aria-label="逐档胜率待同步"><div class="pbpx-head"><h3>逐档对阵胜率</h3><span>等待比赛与数据同步</span></div><p class="report-muted">本周比赛尚未开始。比赛结束后并完成数据同步后，这里会自动加载逐档胜率走势。</p></section>`;
  }

  const resolveBands = svgMod ? svgMod.resolveBands : () => [];

  root.JFFLPbpChart = {
    render,
    decorate,
    bind,
    nearestPointIndex,
    resolveBands,
    sha256Hex: (bytes) => root.JFFLUtils?.sha256Hex?.(bytes) || '',
    loadSnapshot,
    reset,
    displayMatch,
    displayData,
    legacy,
    placeholder,
    ready: () => pending || Promise.resolve(),
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLPbpChart;
})(typeof globalThis !== 'undefined' ? globalThis : this);
