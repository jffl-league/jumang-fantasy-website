/* Shared browser/Node utility helpers for JFFL static pages. */
(function (root) {
  'use strict';

  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );

  const fixed = (n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : '—');

  const stamp = (v) =>
    v
      ? new Intl.DateTimeFormat('zh-CN', {
          timeZone: 'Asia/Shanghai',
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
          hour12: false,
        }).format(new Date(v))
      : '未提供';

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
        edgeApiEnabled() || new URLSearchParams(root.location?.search || '').get('pbpSeed') === '1'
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

  const api = {
    esc,
    fixed,
    stamp,
    debounce,
    edgeApiEnabled,
    seedEnabled,
    avatar,
    bindFallbackImages,
    images: bindFallbackImages,
  };

  root.JFFLUtils = api;
  root.esc = esc;
  root.fixed = fixed;
  root.stamp = stamp;
  root.avatar = avatar;
  root.images = bindFallbackImages;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
