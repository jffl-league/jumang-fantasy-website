/* Shared browser/Node utility helpers for JFFL static pages. */
(
  /** @param {any} root */ function (root) {
    'use strict';

    const esc = (v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
      );

    const fixed = (n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : '—');

    /**
     * Validate an IANA timezone string via Intl.DateTimeFormat.
     * @param {unknown} tz
     * @returns {boolean}
     */
    function isValidTimeZone(tz) {
      if (typeof tz !== 'string') return false;
      const trimmed = tz.trim();
      if (!trimmed) return false;
      try {
        new Intl.DateTimeFormat('en-US', { timeZone: trimmed }).format(new Date(0));
        return true;
      } catch {
        return false;
      }
    }

    /**
     * Resolve the active display timezone:
     * explicit > global JFFL_FORCE_TZ > URL ?tz= > localStorage('jfflTimeZone') > browser/system TZ > Asia/Shanghai.
     * @param {string=} explicitTz
     * @returns {string}
     */
    function resolveTimeZone(explicitTz) {
      if (isValidTimeZone(explicitTz)) return String(explicitTz).trim();
      if (isValidTimeZone(root.JFFL_FORCE_TZ)) return String(root.JFFL_FORCE_TZ).trim();
      try {
        const qTz = new URLSearchParams(root.location?.search || '').get('tz');
        if (isValidTimeZone(qTz)) return String(qTz).trim();
      } catch {
        /* ignore */
      }
      try {
        const saved = root.localStorage?.getItem('jfflTimeZone');
        if (isValidTimeZone(saved)) return String(saved).trim();
      } catch {
        /* ignore */
      }
      try {
        const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
        if (isValidTimeZone(detected)) return detected;
      } catch {
        /* ignore */
      }
      return 'Asia/Shanghai';
    }

    /**
     * Extract normalized 24-hour date/time components in a given IANA timezone.
     * @param {Date} date
     * @param {string} timeZone
     * @returns {{ year: string, month: string, day: string, hour: string, minute: string, second: string, weekday: string }}
     */
    function getDatePartsInTimeZone(date, timeZone) {
      const parts = new Intl.DateTimeFormat('en-US', {
        timeZone,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        weekday: 'short',
        hourCycle: 'h23',
      }).formatToParts(date);
      /** @type {Record<string, string>} */
      const map = {};
      for (const part of parts) {
        if (part.type !== 'literal') map[part.type] = part.value;
      }
      const rawHour = map.hour || '00';
      const hour = rawHour === '24' ? '00' : rawHour.padStart(2, '0');
      return {
        year: map.year || '0000',
        month: (map.month || '01').padStart(2, '0'),
        day: (map.day || '01').padStart(2, '0'),
        hour,
        minute: (map.minute || '00').padStart(2, '0'),
        second: (map.second || '00').padStart(2, '0'),
        weekday: map.weekday || 'Sun',
      };
    }

    /**
     * Compute UTC offset label (e.g. 'UTC', 'UTC+8', 'UTC-8', 'UTC+5:30') at a specific instant.
     * @param {Date} date
     * @param {string} timeZone
     * @returns {string}
     */
    function formatUtcOffset(date, timeZone) {
      const p = getDatePartsInTimeZone(date, timeZone);
      const asUtcMs = Date.UTC(
        Number(p.year),
        Number(p.month) - 1,
        Number(p.day),
        Number(p.hour),
        Number(p.minute),
        Number(p.second)
      );
      const actualUtcMs = Date.UTC(
        date.getUTCFullYear(),
        date.getUTCMonth(),
        date.getUTCDate(),
        date.getUTCHours(),
        date.getUTCMinutes(),
        date.getUTCSeconds()
      );
      const diffMin = Math.round((asUtcMs - actualUtcMs) / 60000);
      if (diffMin === 0) return 'UTC';
      const sign = diffMin > 0 ? '+' : '-';
      const absMin = Math.abs(diffMin);
      const hh = Math.floor(absMin / 60);
      const mm = absMin % 60;
      return mm ? `UTC${sign}${hh}:${String(mm).padStart(2, '0')}` : `UTC${sign}${hh}`;
    }

    /**
     * Parse a timestamp input into a valid Date or null.
     * @param {unknown} value
     * @returns {Date | null}
     */
    function parseValidDate(value) {
      if (!value) return null;
      const d = value instanceof Date ? value : new Date(/** @type {string | number} */ (value));
      return Number.isNaN(d.getTime()) ? null : d;
    }

    /**
     * Return timezone metadata and display labels for the given instant / timezone override.
     * @param {{ date?: unknown, timeZone?: string }=} opts
     * @returns {{ timeZone: string, offset: string, shortLabel: string, displayLabel: string }}
     */
    function getLocalTimeZoneInfo(opts = {}) {
      const tz = resolveTimeZone(opts.timeZone);
      const d = parseValidDate(opts.date) || new Date();
      const offset = formatUtcOffset(d, tz);
      const displayLabel = tz === 'UTC' || tz === 'Etc/UTC' ? 'UTC' : `${tz} (${offset})`;
      return {
        timeZone: tz,
        offset,
        shortLabel: offset,
        displayLabel,
      };
    }

    /**
     * Format an ISO/Date timestamp into unified 'YYYY/MM/DD HH:mm' (or with seconds / without year / with TZ).
     * @param {unknown} iso
     * @param {{ timeZone?: string, seconds?: boolean, includeYear?: boolean, includeTz?: boolean, fallback?: string }=} opts
     * @returns {string}
     */
    function formatLocalStamp(iso, opts = {}) {
      const fallback = opts.fallback !== undefined ? opts.fallback : '未提供';
      const d = parseValidDate(iso);
      if (!d) return fallback;
      const tz = resolveTimeZone(opts.timeZone);
      const p = getDatePartsInTimeZone(d, tz);
      const datePart =
        opts.includeYear === false ? `${p.month}/${p.day}` : `${p.year}/${p.month}/${p.day}`;
      const timePart = opts.seconds ? `${p.hour}:${p.minute}:${p.second}` : `${p.hour}:${p.minute}`;
      const base = `${datePart} ${timePart}`;
      return opts.includeTz ? `${base} ${formatUtcOffset(d, tz)}` : base;
    }

    /**
     * Short offset label (e.g. 'UTC-8', 'UTC+8', 'UTC') for a given instant.
     * @param {unknown=} dateOrIso
     * @param {string=} explicitTz
     * @returns {string}
     */
    function tzLabel(dateOrIso, explicitTz) {
      return getLocalTimeZoneInfo({ date: dateOrIso, timeZone: explicitTz }).shortLabel;
    }

    /**
     * Full timezone display label (e.g. 'America/Los_Angeles (UTC-8)') for a given instant.
     * @param {unknown=} dateOrIso
     * @param {string=} explicitTz
     * @returns {string}
     */
    function tzDisplay(dateOrIso, explicitTz) {
      return getLocalTimeZoneInfo({ date: dateOrIso, timeZone: explicitTz }).displayLabel;
    }

    /**
     * @param {unknown} v
     * @param {{ timeZone?: string, seconds?: boolean, includeYear?: boolean, includeTz?: boolean, fallback?: string }=} opts
     * @returns {string}
     */
    const stamp = (v, opts) => formatLocalStamp(v, { fallback: '未提供', ...(opts || {}) });

    function debounce(fn, waitMs) {
      let timer = null;
      return (...args) => {
        if (timer !== null) clearTimeout(timer);
        timer = setTimeout(() => {
          timer = null;
          fn(...args);
        }, waitMs);
      };
    }

    function edgeApiEnabled() {
      try {
        return (
          Boolean(root.JFFL_ENABLE_EDGE_API) ||
          new URLSearchParams(root.location?.search || '').get('edgeApi') === '1'
        );
      } catch {
        return Boolean(root.JFFL_ENABLE_EDGE_API);
      }
    }

    function seedEnabled() {
      try {
        return (
          edgeApiEnabled() ||
          new URLSearchParams(root.location?.search || '').get('pbpSeed') === '1'
        );
      } catch {
        return edgeApiEnabled();
      }
    }

    function avatar(url, name, cls = 'avatar') {
      const label = String(name ?? '');
      return `<span class="${cls}"><span>${esc(label.slice(0, 1))}</span>${url && /^(https:\/\/|assets\/|\.\.\/assets\/)/.test(url) ? `<img src="${esc(url)}" alt="${esc(label)}" loading="lazy" referrerpolicy="no-referrer">` : ''}</span>`;
    }

    function bindFallbackImages(scope) {
      const rootNode = scope || (typeof document !== 'undefined' ? document : null);
      if (!rootNode) return;
      rootNode.querySelectorAll('.avatar img,.player-photo img').forEach((img) => {
        if (img.dataset.bound) return;
        img.dataset.bound = '1';
        img.addEventListener('error', () => {
          img.hidden = true;
        });
        if (img.complete && !img.naturalWidth) img.hidden = true;
      });
    }

    const SHA256_K = new Uint32Array([
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
      0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
      0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
      0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
      0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
      0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
      0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
      0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
      0xc67178f2,
    ]);

    /**
     * Pure-JS FIPS 180-4 SHA-256 fallback for plain HTTP IP origins where WebCrypto is disabled.
     * @param {Uint8Array} bytes
     * @returns {string}
     */
    function sha256Hex(bytes) {
      const len = bytes.length;
      const bitLenHi = Math.floor((len * 8) / 0x100000000);
      const bitLenLo = (len * 8) >>> 0;
      const padLen = ((len + 9 + 63) & ~63) >>> 0;
      const buf = new Uint8Array(padLen);
      buf.set(bytes);
      buf[len] = 0x80;
      const dv = new DataView(buf.buffer);
      dv.setUint32(padLen - 8, bitLenHi, false);
      dv.setUint32(padLen - 4, bitLenLo, false);

      let h0 = 0x6a09e667;
      let h1 = 0xbb67ae85;
      let h2 = 0x3c6ef372;
      let h3 = 0xa54ff53a;
      let h4 = 0x510e527f;
      let h5 = 0x9b05688c;
      let h6 = 0x1f83d9ab;
      let h7 = 0x5be0cd19;
      const w = new Uint32Array(64);
      const rotr = (x, n) => (x >>> n) | (x << (32 - n));

      for (let off = 0; off < padLen; off += 64) {
        for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
        for (let i = 16; i < 64; i++) {
          const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
          const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
          w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
        }
        let a = h0;
        let b = h1;
        let c = h2;
        let d = h3;
        let e = h4;
        let f = h5;
        let g = h6;
        let h = h7;
        for (let i = 0; i < 64; i++) {
          const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
          const ch = (e & f) ^ (~e & g);
          const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
          const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
          const maj = (a & b) ^ (a & c) ^ (b & c);
          const temp2 = (S0 + maj) >>> 0;
          h = g;
          g = f;
          f = e;
          e = (d + temp1) >>> 0;
          d = c;
          c = b;
          b = a;
          a = (temp1 + temp2) >>> 0;
        }
        h0 = (h0 + a) >>> 0;
        h1 = (h1 + b) >>> 0;
        h2 = (h2 + c) >>> 0;
        h3 = (h3 + d) >>> 0;
        h4 = (h4 + e) >>> 0;
        h5 = (h5 + f) >>> 0;
        h6 = (h6 + g) >>> 0;
        h7 = (h7 + h) >>> 0;
      }
      return [h0, h1, h2, h3, h4, h5, h6, h7].map((v) => v.toString(16).padStart(8, '0')).join('');
    }

    /**
     * @param {ArrayBuffer} buffer
     * @returns {Promise<string>}
     */
    async function digestSha256Hex(buffer) {
      if (root.crypto?.subtle) {
        return Array.from(new Uint8Array(await root.crypto.subtle.digest('SHA-256', buffer)), (b) =>
          b.toString(16).padStart(2, '0')
        ).join('');
      }
      return sha256Hex(new Uint8Array(buffer));
    }

    /**
     * Normalize text for case/accent-insensitive search matching.
     * @param {unknown} value
     * @returns {string}
     */
    function normalizeText(value) {
      return String(value ?? '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/[^\p{L}\p{N}/]+/gu, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    }

    /**
     * Compact normalized text by stripping spaces.
     * @param {unknown} value
     * @returns {string}
     */
    function compactText(value) {
      return normalizeText(value).replace(/ /g, '');
    }

    /**
     * Split a search query into normalized tokens.
     * @param {unknown} query
     * @returns {string[]}
     */
    function queryTokens(query) {
      const norm = normalizeText(query);
      return norm ? norm.split(' ').filter(Boolean) : [];
    }

    /**
     * Format a finite number with thousands commas and up to 2 decimal places.
     * @param {unknown} value
     * @returns {string}
     */
    function formatNumber(value) {
      if (value === null || value === undefined || value === '') return '—';
      const num = Number(value);
      if (!Number.isFinite(num)) return '—';
      const rounded = Math.round(num * 100) / 100;
      const [intPart, decPart] = String(Math.abs(rounded)).split('.');
      const withCommas = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
      const sign = rounded < 0 ? '-' : '';
      return `${sign}${withCommas}${decPart ? `.${decPart}` : ''}`;
    }

    /**
     * Return localStorage if accessible, otherwise null.
     * @returns {Storage | null}
     */
    function safeLocalStorage() {
      try {
        return root.localStorage || null;
      } catch {
        return null;
      }
    }

    const api = {
      esc,
      fixed,
      stamp,
      normalizeText,
      compactText,
      queryTokens,
      formatNumber,
      safeLocalStorage,
      isValidTimeZone,
      resolveTimeZone,
      getDatePartsInTimeZone,
      formatUtcOffset,
      getLocalTimeZoneInfo,
      formatLocalStamp,
      tzLabel,
      tzDisplay,
      debounce,
      edgeApiEnabled,
      seedEnabled,
      avatar,
      bindFallbackImages,
      images: bindFallbackImages,
      sha256Hex,
      digestSha256Hex,
    };

    // Merge when a partial JFFLUtils already exists (e.g. unit test mocks) so real helpers backfill cleanly.
    root.JFFLUtils = root.JFFLUtils ? { ...api, ...root.JFFLUtils } : api;
    root.esc = esc;
    root.fixed = fixed;
    root.stamp = stamp;
    root.avatar = avatar;
    root.images = bindFallbackImages;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
  }
)(typeof globalThis !== 'undefined' ? globalThis : this);
