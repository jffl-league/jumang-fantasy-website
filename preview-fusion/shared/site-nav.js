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

  function closeDropdowns(d, except = null) {
    if (!d?.querySelectorAll) return;
    Array.from(d.querySelectorAll('.nav-dropdown')).forEach((dd) => {
      if (dd === except) return;
      dd.classList.remove('is-open');
      const trig = dd.querySelector?.('.nav-trigger');
      if (trig?.setAttribute) trig.setAttribute('aria-expanded', 'false');
    });
  }

  function bindNavDropdowns(doc) {
    const d = doc || (typeof document !== 'undefined' ? document : null);
    if (!d?.querySelectorAll) return;
    const dropdowns = Array.from(d.querySelectorAll('.nav-dropdown'));
    if (!dropdowns.length) return;

    dropdowns.forEach((dd) => {
      if (dd.getAttribute?.('data-nav-bound') === '1') return;
      dd.setAttribute?.('data-nav-bound', '1');
      const trigger = dd.querySelector?.('.nav-trigger');
      if (!trigger) return;

      const setExpanded = (open) => {
        if (trigger.setAttribute) trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
      };

      dd.addEventListener('mouseenter', () => {
        setExpanded(true);
      });
      dd.addEventListener('mouseleave', () => {
        if (!dd.classList.contains('is-open')) setExpanded(false);
      });
      dd.addEventListener('focusin', () => {
        setExpanded(true);
      });
      dd.addEventListener('focusout', (ev) => {
        const next = ev?.relatedTarget;
        if (next && dd.contains?.(next)) return;
        if (!dd.classList.contains('is-open')) setExpanded(false);
      });

      let lastPointerType = '';
      trigger.addEventListener('pointerdown', (ev) => {
        lastPointerType = ev?.pointerType || '';
      });
      trigger.addEventListener('click', (ev) => {
        const isTouchLike =
          lastPointerType === 'touch' ||
          Boolean(root.matchMedia && root.matchMedia('(hover: none)').matches);
        lastPointerType = '';
        if (isTouchLike && !dd.classList.contains('is-open')) {
          ev?.preventDefault?.();
          closeDropdowns(d, dd);
          dd.classList.add('is-open');
          setExpanded(true);
        } else {
          dd.classList.remove('is-open');
          setExpanded(false);
        }
      });
    });

    if (d.addEventListener && d.documentElement?.getAttribute?.('data-nav-global-bound') !== '1') {
      d.documentElement?.setAttribute?.('data-nav-global-bound', '1');
      d.addEventListener('click', (ev) => {
        const target = ev?.target;
        const inside = target?.closest ? target.closest('.nav-dropdown') : null;
        if (!inside) closeDropdowns(d);
      });
      d.addEventListener('keydown', (ev) => {
        if (ev?.key === 'Escape') closeDropdowns(d);
      });
    }
  }

  function bindNavLinks(selector = 'nav a') {
    if (typeof document === 'undefined') return;
    bindNavDropdowns(document);
    const links = Array.from(document.querySelectorAll(selector));
    links.forEach((a) => {
      a.addEventListener('click', () => {
        const inMenu = Boolean(a.closest?.('.nav-menu'));
        if (inMenu) {
          const dropdown = a.closest?.('.nav-dropdown');
          const parentTrigger = dropdown?.querySelector?.('.nav-trigger');
          links.forEach((n) => {
            n.classList.toggle('active', n === a || n === parentTrigger);
          });
          closeDropdowns(document);
          return;
        }
        if (a.classList.contains('nav-trigger')) {
          const isTouch = Boolean(root.matchMedia && root.matchMedia('(hover: none)').matches);
          if (isTouch) return;
        }
        links.forEach((n) => n.classList.toggle('active', n === a));
        closeDropdowns(document);
      });
    });
  }

  function buildSiteNavItems({ basePath = './', includeAtlas = false, includeIntel = false } = {}) {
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
    if (includeIntel) {
      items.push({ id: 'intel', label: 'AI 情报包', href: `${base}intel/` });
    }
    return items;
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => bindNavDropdowns(document));
    } else {
      bindNavDropdowns(document);
    }
  }

  const api = { resolveSkin, applySkin, bindNavLinks, bindNavDropdowns, buildSiteNavItems };
  root.JFFLSiteNav = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
