/* Compare tray, modal panel, and canonical key controller for center-list. */
(function (root) {
  'use strict';

  function createCompareController(ctx) {
    const { boardMod, weeksLabel } = ctx;
    function boardCompareAllowed() {
      const doc = ctx.getLatestReference().status === 'ready' ? ctx.getLatestReference().doc : null;
      return Boolean(ctx.uiState.scope === ctx.SCOPE_BOARD && ctx.referenceDisplayAllowed(doc));
    }

    function getCompareContext() {
      if (!ctx.compareMod) return null;
      const boardAllowed = boardCompareAllowed();
      const inputs = [
        ctx.getLatestModel(),
        ctx.getBaseModel(),
        ctx.getLatestReference().doc,
        ctx.getLatestReference().status,
        boardAllowed,
        ctx.uiState.boardRange,
        ctx.getByeCacheMap(),
        ctx.getLatestRecap().doc,
        ctx.getLatestModel() ? ctx.getLatestModel().league : '',
        ctx.getLatestModel() ? ctx.getLatestModel().rulesState : '',
        ctx.uiState.snakeDraft,
      ];
      if (
        ctx.ctrl.compareCtxInputs &&
        ctx.ctrl.compareCtxValue &&
        inputs.length === ctx.ctrl.compareCtxInputs.length &&
        inputs.every((v, i) => v === ctx.ctrl.compareCtxInputs[i])
      ) {
        return ctx.ctrl.compareCtxValue;
      }
      const atlasRows =
        ctx.getLatestModel() && Array.isArray(ctx.getLatestModel().rows)
          ? ctx.getLatestModel().rows
          : [];
      const baseRows =
        ctx.getBaseModel() && Array.isArray(ctx.getBaseModel().rows) ? ctx.getBaseModel().rows : [];
      const atlasByEspn = {};
      for (const row of atlasRows) if (row && row.espnId) atlasByEspn[String(row.espnId)] = row;
      const baseByEspn = {};
      for (const row of baseRows) {
        if (row && row.espnId && !baseByEspn[String(row.espnId)]) {
          baseByEspn[String(row.espnId)] = row;
        }
      }
      const boardRows =
        boardAllowed && boardMod && ctx.getLatestReference().doc
          ? boardMod.enrichRows(ctx.getLatestReference().doc, {
              atlasByEspn,
              baseByEspn,
              byeMap: ctx.getByeCacheMap(),
            })
          : [];
      const recapEvents = [];
      const recapLeagues =
        ctx.getLatestRecap().status === 'ready' &&
        ctx.getLatestRecap().doc &&
        ctx.getLatestRecap().doc.leagues
          ? ctx.getLatestRecap().doc.leagues
          : {};
      for (const slug of Object.keys(recapLeagues)) {
        const events = recapLeagues[slug] && recapLeagues[slug].events;
        if (Array.isArray(events)) {
          for (const ev of events) recapEvents.push(ev);
        }
      }
      ctx.ctrl.compareCtxInputs = inputs;
      ctx.ctrl.compareCtxValue = ctx.compareMod.buildCompareContext({
        atlasRows,
        baseRows,
        boardRows,
        boardAllowed,
        recapEvents,
        byeMap: ctx.getByeCacheMap(),
        rangeLimit: boardMod ? boardMod.normalizeBoardRange(ctx.uiState.boardRange) : 400,
        snake: ctx.uiState.snakeDraft,
        meta: {
          league: ctx.getLatestModel() ? ctx.getLatestModel().league : '',
          leagueName: ctx.getLatestModel()
            ? ctx.getLatestModel().leagueName || ctx.getLatestModel().league
            : '',
          season:
            (ctx.getLatestModel() && ctx.getLatestModel().season) ||
            (ctx.getBaseModel() && ctx.getBaseModel().meta && ctx.getBaseModel().meta.season) ||
            null,
          weeksLabel: weeksLabel((ctx.getLatestModel() && ctx.getLatestModel().weeksReg) || []),
          rulesReady: Boolean(ctx.getLatestModel() && ctx.getLatestModel().rulesState === 'ready'),
        },
      });
      return ctx.ctrl.compareCtxValue;
    }

    function canonicalCompareKeyOf(row) {
      if (!row) return '';
      const base =
        ctx.compareMod && typeof ctx.compareMod.canonicalKeyFor === 'function'
          ? ctx.compareMod.canonicalKeyFor(row)
          : row.espnId
            ? `espn:${row.espnId}`
            : String(row.playerKey || row.id || '').trim();
      const cmpCtx = getCompareContext();
      if (cmpCtx && ctx.compareMod) {
        const viaAlias =
          (row.playerKey && ctx.compareMod.resolveAlias(row.playerKey, cmpCtx)) ||
          (row.id && ctx.compareMod.resolveAlias(row.id, cmpCtx)) ||
          base;
        if (cmpCtx.profilesByKey && cmpCtx.profilesByKey[viaAlias]) return viaAlias;
      }
      return ctx.compareMod && cmpCtx ? ctx.compareMod.resolveAlias(base, cmpCtx) || base : base;
    }

    function canonicalCompareKey(rawKey) {
      const text = String(rawKey ?? '').trim();
      if (!text) return '';
      const cmpCtx = getCompareContext();
      return ctx.compareMod && cmpCtx ? ctx.compareMod.resolveAlias(text, cmpCtx) || text : text;
    }

    function isComparedCanonical(rowOrKey) {
      if (!ctx.followStore) return false;
      const canonical =
        typeof rowOrKey === 'string'
          ? canonicalCompareKey(rowOrKey)
          : canonicalCompareKeyOf(rowOrKey);
      const raw =
        typeof rowOrKey === 'string'
          ? rowOrKey.trim()
          : String(rowOrKey.playerKey || rowOrKey.id || '').trim();
      const cmpCtx = getCompareContext();
      return ctx.followStore
        .compares()
        .some(
          (k) =>
            k === canonical ||
            k === raw ||
            (ctx.compareMod && cmpCtx && ctx.compareMod.resolveAlias(k, cmpCtx) === canonical)
        );
    }

    function reconcileCompareStore() {
      const keys = ctx.followStore ? ctx.followStore.compares() : [];
      const ready = Boolean(
        ctx.getLatestModel() &&
        ctx.getBaseModel() &&
        ctx.getLatestBase().status === 'ready' &&
        ctx.compareMod
      );
      const cmpCtx = getCompareContext();
      if (!ctx.compareMod || !ctx.followStore) {
        return { keys, displayKeys: keys, changed: false, removedCount: 0, pending: true };
      }
      const res = ctx.compareMod.reconcileCompareList(keys, cmpCtx, { ready });
      if (!res.pending && res.changed) {
        ctx.followStore.clearCompare();
        for (const key of res.keys) {
          const p = cmpCtx && cmpCtx.profilesByKey ? cmpCtx.profilesByKey[key] : null;
          ctx.followStore.toggleCompare(key, p ? { name: p.name, position: p.pos } : undefined);
        }
        if (res.removedCount > 0) {
          ctx.uiState.compareNotice = `已清理 ${res.removedCount} 个在当前可展示名单中失效或不可用的历史对比项（被筛选隐藏的球员不会清理）。`;
        }
      }
      return res;
    }

    function syncCompareBodyLock(lock) {
      if (!ctx.doc.body || !ctx.doc.body.style) return;
      if (lock) {
        if (ctx.ctrl.savedBodyOverflow === null)
          ctx.ctrl.savedBodyOverflow = ctx.doc.body.style.overflow || '';
        ctx.doc.body.style.overflow = 'hidden';
      } else if (ctx.ctrl.savedBodyOverflow !== null) {
        ctx.doc.body.style.overflow = ctx.ctrl.savedBodyOverflow;
        ctx.ctrl.savedBodyOverflow = null;
      }
    }

    function syncCompareTraySpacing() {
      const active = Boolean(ctx.uiState.compareOpen);
      for (const elNode of [ctx.rootEl, ctx.doc.body]) {
        if (!elNode || !elNode.classList) continue;
        if (active && typeof elNode.classList.add === 'function')
          elNode.classList.add('has-center-compare-tray');
        else if (!active && typeof elNode.classList.remove === 'function')
          elNode.classList.remove('has-center-compare-tray');
      }
      if (ctx.rootEl.style && typeof ctx.rootEl.style.setProperty === 'function') {
        const h =
          active && ctx.refs.compareTray && !ctx.refs.compareTray.hidden
            ? Number(ctx.refs.compareTray.offsetHeight) || 92
            : 0;
        ctx.rootEl.style.setProperty('--center-cmp-tray-space', `${Math.round(h) + 28}px`);
        if (
          ctx.doc.body &&
          ctx.doc.body.style &&
          typeof ctx.doc.body.style.setProperty === 'function'
        ) {
          ctx.doc.body.style.setProperty('--center-cmp-tray-space', `${Math.round(h) + 28}px`);
        }
      }
    }

    function renderComparePanel(prebuiltModel) {
      const host = ctx.refs.comparePanel;
      if (!ctx.compareMod) {
        if (host) {
          host.hidden = true;
          host.innerHTML = '';
        }
        syncCompareBodyLock(false);
        return;
      }
      if (!ctx.uiState.comparePanelOpen) {
        if (host) {
          host.hidden = true;
          host.innerHTML = '';
        }
        syncCompareBodyLock(false);
        ctx.ctrl.panelFocusPending = false;
        return;
      }
      const res = reconcileCompareStore();
      const cmpCtx = getCompareContext();
      const model =
        prebuiltModel && prebuiltModel.count === res.keys.length
          ? prebuiltModel
          : ctx.compareMod.buildComparisonModel(res.keys, cmpCtx, ctx.ctrl.compareColorSlots);
      ctx.ctrl.compareColorSlots = model.colorSlots || ctx.ctrl.compareColorSlots;
      if (host) {
        host.hidden = false;
        host.innerHTML = ctx.compareMod.renderComparePanel(model, {
          notice: ctx.uiState.compareNotice,
        });
        if (ctx.ctrl.panelFocusPending && typeof host.querySelector === 'function') {
          const closeBtn = host.querySelector('.center-cmp-close');
          if (closeBtn && typeof closeBtn.focus === 'function')
            closeBtn.focus({ preventScroll: true });
        }
      }
      ctx.ctrl.panelFocusPending = false;
      syncCompareBodyLock(true);
    }

    function focusTriggerSelector(hit) {
      if (!hit || typeof hit.getAttribute !== 'function') return '#center-compare-toggle';
      const action = hit.getAttribute('data-center-action');
      if (!action) return '#center-compare-toggle';
      const escAttr = (v) => String(v ?? '').replace(/[\\"]/g, (ch) => `\\${ch}`);
      const baseKey = hit.getAttribute('data-base-key');
      if (baseKey) {
        return `[data-center-action="${escAttr(action)}"][data-base-key="${escAttr(baseKey)}"]`;
      }
      return `[data-center-action="${escAttr(action)}"]`;
    }

    function instantScrollTop(y) {
      if (typeof root.scrollTo !== 'function') return;
      const top = Math.max(0, Number(y) || 0);
      try {
        root.scrollTo({ top, left: 0, behavior: 'instant' });
      } catch (_err) {
        root.scrollTo(0, top);
      }
    }

    function openComparePanel(trigger) {
      if (!ctx.compareMod || !ctx.uiState.compareOpen) ctx.uiState.compareOpen = true;
      const res = reconcileCompareStore();
      if (res.keys.length < 2) {
        ctx.uiState.compareNotice = `还需选择 ${Math.max(0, 2 - res.keys.length)} 人才能开始比较`;
        ctx.render();
        return;
      }
      ctx.ctrl.compareReturnView = {
        scrollY: Number(root.scrollY) || 0,
        selector: focusTriggerSelector(trigger),
        focusEl: ctx.doc.activeElement || null,
      };
      ctx.uiState.comparePanelOpen = true;
      ctx.uiState.compareNotice = '';
      ctx.ctrl.panelFocusPending = true;
      ctx.render();
    }

    function closeComparePanel(opts = {}) {
      const saved = ctx.ctrl.compareReturnView;
      ctx.ctrl.compareReturnView = null;
      ctx.uiState.comparePanelOpen = false;
      if (opts.toSelect) ctx.uiState.compareOpen = true;
      ctx.render();
      const y = saved && Number.isFinite(saved.scrollY) ? saved.scrollY : Number(root.scrollY) || 0;
      instantScrollTop(y);
      let target = null;
      if (saved && saved.selector && typeof ctx.doc.querySelector === 'function') {
        target = ctx.doc.querySelector(saved.selector);
      }
      if (!target && saved && saved.focusEl && typeof saved.focusEl.focus === 'function') {
        target = saved.focusEl.isConnected === false ? null : saved.focusEl;
      }
      if (!target)
        target =
          ctx.refs.compareToggle ||
          (typeof ctx.doc.querySelector === 'function'
            ? ctx.doc.querySelector('#center-compare-toggle')
            : null);
      if (target && typeof target.focus === 'function') {
        try {
          target.focus({ preventScroll: true });
        } catch (_err) {
          target.focus();
        }
      }
      instantScrollTop(y);
    }

    function handleCompareToggleAction(keyRaw, info, opts = {}) {
      if (!ctx.followStore || !keyRaw) return;
      const canonical = canonicalCompareKey(keyRaw) || String(keyRaw).trim();
      const wasCompared = isComparedCanonical(canonical);
      if (opts.forceRemove && !wasCompared) {
        ctx.render();
        return;
      }
      const result = ctx.followStore.toggleCompare(canonical, info);
      if (!wasCompared && result.limitReached) {
        if (opts.hit && 'checked' in opts.hit) opts.hit.checked = false;
        ctx.uiState.compareNotice =
          '最多对比 4 人，请先移出一名球员（第 5 个勾选已立即取消，原前 4 人不变）';
      } else {
        ctx.uiState.compareNotice = wasCompared ? '已移出对比' : '已加入对比';
      }
      ctx.render();
    }

    function renderCompareTray() {
      const host = ctx.refs.compareTray;
      const res = reconcileCompareStore();
      const count = res.keys.length;
      if (ctx.refs.compareToggle) {
        ctx.refs.compareToggle.textContent = ctx.uiState.compareOpen
          ? `退出选人（${count}/4）`
          : `多人对比${count ? `（${count}/4）` : ''}`;
        ctx.refs.compareToggle.setAttribute(
          'aria-expanded',
          ctx.uiState.compareOpen ? 'true' : 'false'
        );
        ctx.refs.compareToggle.setAttribute(
          'aria-pressed',
          ctx.uiState.compareOpen ? 'true' : 'false'
        );
      }
      if (host) {
        if (!ctx.uiState.compareOpen) {
          host.hidden = true;
          host.innerHTML = '';
        } else if (ctx.compareMod) {
          host.hidden = false;
          const cmpCtx = getCompareContext();
          const fullModel = ctx.compareMod.buildComparisonModel(
            res.keys,
            cmpCtx,
            ctx.ctrl.compareColorSlots
          );
          ctx.ctrl.compareColorSlots = fullModel.colorSlots || ctx.ctrl.compareColorSlots;
          const itemByKey = {};
          for (const it of fullModel.items) itemByKey[it.key] = it;
          const trayItems = res.keys.map((key, idx) => {
            if (itemByKey[key]) return itemByKey[key];
            return {
              key,
              name: res.pending ? '身份核对中…' : '未载入球员',
              pos: '—',
              color: ctx.compareMod.COMPARE_PALETTE[idx % ctx.compareMod.COMPARE_PALETTE.length],
            };
          });
          host.innerHTML = ctx.compareMod.renderCandidateTray({
            items: trayItems,
            limit: ctx.compareMod.MAX_COMPARE,
            notice: ctx.uiState.compareNotice,
          });
          renderComparePanel(fullModel);
          syncCompareTraySpacing();
          return;
        } else {
          host.hidden = true;
          host.innerHTML = '';
        }
      }
      renderComparePanel();
      syncCompareTraySpacing();
    }

    return {
      boardCompareAllowed,
      getCompareContext,
      canonicalCompareKeyOf,
      canonicalCompareKey,
      isComparedCanonical,
      reconcileCompareStore,
      syncCompareBodyLock,
      syncCompareTraySpacing,
      renderComparePanel,
      focusTriggerSelector,
      instantScrollTop,
      openComparePanel,
      closeComparePanel,
      handleCompareToggleAction,
      renderCompareTray,
    };
  }

  const api = { createCompareController };
  root.JFFLAtlasCenterListCompare = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
