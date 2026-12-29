/* Shared navigation & skin helpers for JFFL multi-page static shell. */
(function (root) {
  'use strict';

  const SKIN_STORAGE_KEY = 'jfflSkin';

  function resolveSkin(searchStr, savedValue) {
    try {
      const q = new URLSearchParams(
        typeof searchStr === 'string' ? searchStr : root.location?.search || ''
      );
      const pick = q.get('skin') || (q.get('theme') === 'original' ? 'classic' : null);
      let saved = savedValue;
      if (saved === undefined) {
        try {
          saved = root.localStorage?.getItem(SKIN_STORAGE_KEY);
        } catch {
          saved = null;
        }
      }
      return (pick || saved || 'glory') === 'classic' ? 'classic' : 'glory';
    } catch {
      return 'glory';
    }
  }

  function applySkin(skin, doc) {
    const d = doc || (typeof document !== 'undefined' ? document : null);
    if (!d?.body) return;
    const isClassic = skin === 'classic';
    d.body.classList.toggle('skin-classic', isClassic);
    const tc = d.querySelector('meta[name="theme-color"]');
    if (tc) tc.setAttribute('content', isClassic ? '#181e2e' : '#080d18');
    const n = d.getElementById('skin-toggle-name');
    if (n) n.textContent = isClassic ? '经典版' : '荣耀版';
    const b = d.getElementById('skin-toggle');
    if (b) {
      b.setAttribute(
        'aria-label',
        `当前${isClassic ? '经典版（蓝色）' : '荣耀版（黄色）'}，点击切换到${isClassic ? '荣耀版' : '经典版'}`
      );
    }
    root.JFFLSkin = isClassic ? 'classic' : 'glory';
  }

  function bindNavLinks(selector = 'nav a') {
    if (typeof document === 'undefined') return;
    const links = Array.from(document.querySelectorAll(selector));
    links.forEach((a) => {
      a.addEventListener('click', () => {
        links.forEach((n) => n.classList.toggle('active', n === a));
      });
    });
  }

  function buildSiteNavItems({ basePath = './', includeAtlas = false } = {}) {
    const base = basePath.endsWith('/') ? basePath : `${basePath}/`;
    const items = [
      { id: 'overview', label: '赛周总览', href: `${base}index.html#overview` },
      { id: 'matchups', label: '本周对阵', href: `${base}index.html#matchups` },
      { id: 'standings', label: '球队排名', href: `${base}index.html#standings` },
      { id: 'league', label: '关于联盟', href: `${base}index.html#league` },
    ];
    if (includeAtlas) {
      items.push({ id: 'atlas', label: '球员数据中心', href: `${base}atlas/?center=1` });
    }
    return items;
  }

  const api = { resolveSkin, applySkin, bindNavLinks, buildSiteNavItems };
  root.JFFLSiteNav = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
