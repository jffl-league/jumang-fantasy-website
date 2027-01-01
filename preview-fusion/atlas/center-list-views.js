/* WB-07/WB-08 view columns, headers, editor UI, drag-drop, and scroll/tooltip controller for center-list. */
(function (root) {
  'use strict';

  const NAME_TIP_SELECTOR = '.center-player-link, .center-player-static, .center-board-name-btn';

  function createViewsController(ctx) {
    const {
      ctrl,
      doc,
      rootEl,
      refs,
      uiState,
      viewMod,
      viewEnabled,
      viewStore,
      weeklyMod,
      compareMod,
      boardMod,
      esc,
      SCOPE_ATLAS,
      SCOPE_BASE,
      SCOPE_BOARD,
      BOARD_DEFAULT_SORT,
      DEFAULT_SORT,
      BASE_DEFAULT_SORT,
      COLUMNS,
      BASE_COLUMNS,
      weeksLabel,
      idCompare,
      sortableKeysForScope,
      isPanelScope,
      sortCenterRows,
    } = ctx;
    const win = ctx.rootGlobal || root;

    let pendingViewFocusSelector = '';
    let viewCtxInputs = null;
    let viewCtxValue = null;
    let viewWarningsDismissed = false;
    let viewFocusEditorOnRender = false;
    let viewDragFieldId = '';
    let savedViewBodyOverflow = null;
    let viewNameTipEl = null;
    let viewNamePressTimer = null;
    let viewNameSuppressClick = false;
    let viewNameTipFromFocus = false;

    function viewTableActive() {
      return viewEnabled && (uiState.scope === SCOPE_ATLAS || uiState.scope === SCOPE_BASE);
    }

    function referenceDisplayAllowed(refDoc) {
      return Boolean(refDoc && ['preview', 'ok', 'approved'].includes(refDoc.state));
    }

    function viewBoardAllowed() {
      if (!viewEnabled) return false;
      const latestReference = ctx.getLatestReference();
      const refDoc = latestReference.status === 'ready' ? latestReference.doc : null;
      return referenceDisplayAllowed(refDoc);
    }

    function atlasDst() {
      return (
        viewEnabled &&
        uiState.scope === SCOPE_ATLAS &&
        (uiState.positions.includes('D/ST') || uiState.baseFilter === 'dst')
      );
    }

    function singlePosition() {
      if (atlasDst()) return 'DST';
      if (
        uiState.scope === SCOPE_BASE &&
        (uiState.baseFilter === 'dst' ||
          (uiState.positions.length === 1 && uiState.positions[0] === 'D/ST'))
      )
        return 'DST';
      return uiState.positions.length === 1 ? uiState.positions[0] : '';
    }

    function currentViewModel() {
      const view = viewStore.getCurrentView();
      if (view.id === 'breakdown' || view.id === 'specialist') {
        const pos = singlePosition();
        return {
          ...view,
          ...viewMod.analysisLayout(view.id, pos, ctx.getExpandedPosition() === pos),
        };
      }
      return !uiState.sharedDraft && uiState.scope === SCOPE_ATLAS && view.id === 'general'
        ? { ...view, cols: ['team', 'sr', 'pts', 'avg', 'bye', 'draftDelta'] }
        : view;
    }

    function currentViewNeedsWeekly() {
      if (atlasDst()) return true;
      if (!viewEnabled || !viewMod || !weeklyMod) return false;
      const view = currentViewModel();
      if (!view || !Array.isArray(view.cols)) return false;
      return view.cols.some((fid) =>
        Boolean(viewMod.FIELD_MAP[fid] && viewMod.FIELD_MAP[fid].weekly)
      );
    }

    function needsDst() {
      if (atlasDst()) return true;
      return (
        viewEnabled &&
        singlePosition() === 'DST' &&
        ['specialist', 'breakdown'].includes(currentViewModel().id)
      );
    }

    function isViewFieldSortable(fieldId) {
      if (viewMod && typeof viewMod.isFieldSortable === 'function') {
        return viewMod.isFieldSortable(fieldId, viewBoardAllowed());
      }
      return !viewMod.isFieldBlocked(fieldId, viewBoardAllowed());
    }

    function viewFieldIdForSortKey(sortKey) {
      const f = viewMod.FIELDS.find((item) => item.sortKey === sortKey);
      return f ? f.id : null;
    }

    function activeViewSortKeys() {
      if (!viewEnabled) return sortableKeysForScope(uiState.scope);
      if (isPanelScope(uiState.scope) && uiState.scope !== SCOPE_BOARD) {
        return sortableKeysForScope(uiState.scope);
      }
      const fixed =
        uiState.scope === SCOPE_BOARD
          ? currentViewModel().id === viewMod.DEFAULT_VIEW_ID
            ? ['rank', 'total']
            : ['rank']
          : ['rank', 'name', 'pos'];
      const dynKeys = currentViewModel()
        .cols.filter((fid) => isViewFieldSortable(fid))
        .map((fid) => viewMod.FIELD_MAP[fid].sortKey);
      return [...new Set([...fixed, ...dynKeys])];
    }

    function defaultViewSortForScope(scope) {
      if (scope === SCOPE_BOARD) return BOARD_DEFAULT_SORT;
      if (scope === SCOPE_BASE) return BASE_DEFAULT_SORT;
      return DEFAULT_SORT;
    }

    function defaultDirForViewKey(key) {
      const fid = viewFieldIdForSortKey(key);
      if (fid) return viewMod.FIELD_MAP[fid].defaultDir;
      return 'asc';
    }

    function reconcileViewSort() {
      if (
        !viewEnabled ||
        (uiState.scope !== SCOPE_ATLAS &&
          uiState.scope !== SCOPE_BASE &&
          uiState.scope !== SCOPE_BOARD)
      ) {
        return;
      }
      const next = viewMod.resolveSortAfterViewChange({
        scope: uiState.scope,
        prevSortKey: uiState.sortKey,
        prevSortDir: uiState.sortDir,
        visibleSortKeys: activeViewSortKeys(),
        defaultSort: defaultViewSortForScope(uiState.scope),
      });
      uiState.sortKey = next.key;
      uiState.sortDir = next.dir;
    }

    function getViewProfilesContext() {
      if (!viewEnabled || !compareMod) return null;
      const latestModel = ctx.getLatestModel();
      const baseModel = ctx.getBaseModel();
      const latestReference = ctx.getLatestReference();
      const byeCacheMap = ctx.getByeCacheMap();
      const boardAllowed = viewBoardAllowed();
      const inputs = [
        latestModel,
        baseModel,
        latestReference.doc,
        latestReference.status,
        boardAllowed,
        uiState.boardRange,
        byeCacheMap,
        uiState.snakeDraft,
        latestModel ? latestModel.league : '',
      ];
      if (
        viewCtxInputs &&
        viewCtxValue &&
        inputs.length === viewCtxInputs.length &&
        inputs.every((v, i) => v === viewCtxInputs[i])
      ) {
        return viewCtxValue;
      }
      const atlasRows = latestModel && Array.isArray(latestModel.rows) ? latestModel.rows : [];
      const baseRows = baseModel && Array.isArray(baseModel.rows) ? baseModel.rows : [];
      const atlasByEspn = {};
      for (const row of atlasRows) if (row && row.espnId) atlasByEspn[String(row.espnId)] = row;
      const baseByEspn = {};
      for (const row of baseRows) {
        if (row && row.espnId && !baseByEspn[String(row.espnId)]) {
          baseByEspn[String(row.espnId)] = row;
        }
      }
      const boardRows =
        boardAllowed && boardMod && latestReference.doc
          ? boardMod.enrichRows(latestReference.doc, {
              atlasByEspn,
              baseByEspn,
              byeMap: byeCacheMap,
            })
          : [];
      viewCtxInputs = inputs;
      viewCtxValue = compareMod.buildCompareContext({
        atlasRows,
        baseRows,
        boardRows,
        boardAllowed,
        recapEvents: [],
        byeMap: byeCacheMap,
        rangeLimit: uiState.boardRange,
        snake: uiState.snakeDraft,
        meta: {
          league: latestModel ? latestModel.league : '',
          season: (latestModel && latestModel.season) || viewMod.SEASON,
        },
      });
      return viewCtxValue;
    }

    function viewProfileForRow(row) {
      if (row.dstTeam) return { ...row, seasonPosRank: row.rank, boardK: null };
      const profCtx = getViewProfilesContext();
      const canonical = ctx.canonicalCompareKeyOf(row);
      const p = profCtx && canonical ? profCtx.profilesByKey[canonical] : null;
      if (p) {
        if (p.seasonPosRank == null && row.posRank != null) {
          return { ...p, seasonPosRank: row.posRank };
        }
        return p;
      }
      return {
        team: row.team || row.currentTeam || '',
        pos: row.pos || row.position || '',
        positions: row.eligiblePositions || [row.pos || row.position].filter(Boolean),
        bye: row.bye != null ? row.bye : null,
        total: row.total != null ? row.total : null,
        games: row.games != null ? row.games : null,
        seasonPosRank: row.posRank != null ? row.posRank : null,
        boardK: Number.isInteger(row.displayRank) ? row.displayRank : null,
        boardPosRanks: null,
      };
    }

    function computeViewField(fieldId, row) {
      const field = viewMod.FIELD_MAP[fieldId];
      const opts = {
        boardAllowed: viewBoardAllowed(),
        snake: uiState.snakeDraft,
      };
      if (field && field.weekly) opts.weekly = ctx.weeklyOptionsForRow(row);
      return viewMod.computeField(fieldId, viewProfileForRow(row), opts);
    }

    function dynamicCellsForRow(row) {
      return currentViewModel()
        .cols.map((fid) => viewMod.renderFieldCellHtml(fid, computeViewField(fid, row)))
        .join('');
    }

    function sortViewMainRows(rows) {
      if (uiState.sharedDraft && uiState.sortKey === 'rank') {
        const dir = uiState.sortDir === 'desc' ? -1 : 1;
        return rows.slice().sort((a, b) => {
          if (a.rank == null || b.rank == null)
            return Number(a.rank == null) - Number(b.rank == null);
          return dir * (a.rank - b.rank);
        });
      }
      if (
        uiState.sortKey === 'rank' &&
        !uiState.sharedDraft &&
        uiState.scope === SCOPE_ATLAS &&
        viewBoardAllowed()
      ) {
        const latestReference = ctx.getLatestReference();
        const ranks = new Map(
          (latestReference.doc.rows || []).map((r) => [String(r.espnId), r.displayRank])
        );
        const sign = uiState.sortDir === 'desc' ? -1 : 1;
        return rows.slice().sort((a, b) => {
          if (a.rank == null || b.rank == null)
            return Number(a.rank == null) - Number(b.rank == null) || idCompare(a, b);
          return (
            sign * (a.rank - b.rank) ||
            (ranks.get(String(a.espnId)) ?? Infinity) - (ranks.get(String(b.espnId)) ?? Infinity) ||
            idCompare(a, b)
          );
        });
      }
      if (uiState.sortKey === 'rank' || uiState.sortKey === 'name' || uiState.sortKey === 'pos') {
        return sortCenterRows(rows, { key: uiState.sortKey, dir: uiState.sortDir });
      }
      const fid = viewFieldIdForSortKey(uiState.sortKey);
      if (!fid) return sortCenterRows(rows, { key: 'rank', dir: uiState.sortDir });
      const field = viewMod.FIELD_MAP[fid];
      const opts = { boardAllowed: viewBoardAllowed(), snake: uiState.snakeDraft };
      return viewMod.sortRowsByViewField(
        rows,
        fid,
        { dir: uiState.sortDir },
        (row) => {
          if (field && field.weekly) {
            const profile = viewProfileForRow(row);
            return {
              ...profile,
              name: row.name || profile.name || '',
              weeklyOption: ctx.weeklyOptionsForRow(row),
            };
          }
          return viewProfileForRow(row);
        },
        opts
      );
    }

    function fixedViewThHtml(col) {
      return (
        `<th scope="col" class="${col.className}" id="center-th-${col.key}" aria-sort="none">` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${col.key}" aria-label="按${esc(col.label)}排序">` +
        `<span class="sort-full">${esc(col.label)}</span><span class="sort-short" aria-hidden="true">${esc(col.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${col.key}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }

    function dynamicViewThHtml(field, sortable) {
      if (field.id === 'sr') field = { ...field, label: '位置排名' };
      if (field.id === 'pts' && currentViewModel().id === 'general')
        field = { ...field, label: '总得分' };
      const reason =
        field.id === 'draftDelta'
          ? '选秀排名 − W13 ADP，缺少已授权数据'
          : '依赖历史参考榜：当前参考榜未开放或未授权（G2/G3 门禁），已禁用该字段排序';
      const gateAttr = field.requiresBoard ? ' data-board-gated="1"' : '';
      if (field.spark) {
        return (
          `<th scope="col" class="c-field c-field-${field.id} is-graphic" id="center-th-${field.sortKey}" data-field-col="${field.id}" data-graphic-col="1" aria-sort="none">` +
          `<span class="center-th-graphic"><span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span><span class="center-arrow" aria-hidden="true">◌</span></span>` +
          '</th>'
        );
      }
      if (!sortable) {
        return (
          `<th scope="col" class="c-field c-field-${field.id} is-gated" id="center-th-${field.sortKey}" data-field-col="${field.id}" aria-sort="none"${gateAttr}>` +
          `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${field.sortKey}" data-field-sort="${field.id}" disabled title="${esc(reason)}">` +
          `<span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span>` +
          `<span class="center-arrow" id="center-arrow-${field.sortKey}" aria-hidden="true">⊘</span>` +
          '</button></th>'
        );
      }
      return (
        `<th scope="col" class="c-field c-field-${field.id}" id="center-th-${field.sortKey}" data-field-col="${field.id}" aria-sort="none"${gateAttr}>` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${field.sortKey}" data-field-sort="${field.id}" aria-label="按${esc(field.label)}排序">` +
        `<span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${field.sortKey}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }

    function viewHeadMarkup(scope) {
      const fixedCols = scope === SCOPE_BASE ? BASE_COLUMNS.slice(0, 3) : COLUMNS.slice(0, 3);
      const fixedHtml = fixedCols
        .map((col) =>
          fixedViewThHtml(
            uiState.sharedDraft && col.key === 'rank'
              ? { ...col, label: '选秀排名', short: '选秀' }
              : col
          )
        )
        .join('');
      const dynHtml = currentViewModel()
        .cols.map((fid) => {
          const f = viewMod.FIELD_MAP[fid];
          return f ? dynamicViewThHtml(f, isViewFieldSortable(fid)) : '';
        })
        .join('');
      return fixedHtml + dynHtml;
    }

    function viewContextText() {
      const latestModel = ctx.getLatestModel();
      const leagueName = latestModel?.leagueName || latestModel?.league || '未知';
      const seasonNum =
        latestModel && Number.isFinite(Number(latestModel.season)) && Number(latestModel.season)
          ? Number(latestModel.season)
          : viewMod.SEASON;
      const cutoff =
        latestModel && Array.isArray(latestModel.weeksReg) && latestModel.weeksReg.length
          ? weeksLabel(latestModel.weeksReg)
          : '未知';
      const base = `联盟：${leagueName} · 赛季：${seasonNum} · 数据截至：${atlasDst() ? 'W1–W14' : cutoff}`;
      if (currentViewNeedsWeekly()) {
        const wDoc = ctx.weeklyDocUsable() ? ctrl.latestWeekly.doc : null;
        const view = currentViewModel();
        const settled = wDoc && Array.isArray(wDoc.settledWeeks) ? wDoc.settledWeeks : null;
        const cutoffLabel = atlasDst()
          ? 'W1–W14 · D/ST'
          : settled && settled.length
            ? weeksLabel(settled)
            : cutoff;
        const source =
          wDoc && wDoc.ok !== false
            ? wDoc.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则'
            : 'Atlas 逐周分片 × 当前联盟计分规则';
        const reason =
          !wDoc && ctrl.latestWeekly.reason ? ` · 待就绪：${ctrl.latestWeekly.reason}` : '';
        return `${view?.name || '周分视图'} · ${base} · 统计截止：${cutoffLabel} · 来源：${source}${reason}`;
      }
      return base + (viewBoardAllowed() ? '' : ' · 参考榜未授权（榜单字段显 —）');
    }

    function setNodeClassFlag(node, name, on) {
      if (!node || !node.classList) return;
      if (on) {
        if (typeof node.classList.add === 'function') node.classList.add(name);
      } else if (typeof node.classList.remove === 'function') {
        node.classList.remove(name);
      }
    }

    function activeTableViewWraps() {
      const wraps = [];
      if (uiState.scope === SCOPE_BOARD) {
        const boardWrap =
          typeof rootEl.querySelector === 'function'
            ? rootEl.querySelector('.center-board-wrap')
            : null;
        if (boardWrap) wraps.push(boardWrap);
      } else if (viewTableActive() && refs.tableWrap) {
        wraps.push(refs.tableWrap);
      }
      return wraps;
    }

    function updateViewScrollIndicators() {
      if (!viewEnabled) return;
      let anyScrollable = false;
      for (const wrap of activeTableViewWraps()) {
        const sw = Number(wrap.scrollWidth) || 0;
        const cw = Number(wrap.clientWidth) || 0;
        const sl = Number(wrap.scrollLeft) || 0;
        const scrollable = sw > cw + 1;
        if (scrollable) anyScrollable = true;
        setNodeClassFlag(wrap, 'is-h-scrollable', scrollable);
        setNodeClassFlag(wrap, 'can-scroll-left', scrollable && sl > 2);
        setNodeClassFlag(wrap, 'can-scroll-right', scrollable && sl + cw < sw - 2);
        if (!wrap.__jfflTableViewScrollBound && typeof wrap.addEventListener === 'function') {
          wrap.__jfflTableViewScrollBound = true;
          wrap.addEventListener('scroll', onTableViewScroll, { passive: true });
        }
      }
      if (refs.scrollHint) {
        refs.scrollHint.hidden = !(anyScrollable && !uiState.scrollHintDismissed);
      }
    }

    function onTableViewScroll(event) {
      const wrap = event && event.currentTarget;
      if (wrap && Number(wrap.scrollLeft) > 8) uiState.scrollHintDismissed = true;
      if (!viewNameTipFromFocus) hideViewNameTip();
      updateViewScrollIndicators();
    }

    function onTableViewportResize() {
      hideViewNameTip();
      updateViewScrollIndicators();
    }

    function isNameTruncated(node) {
      if (!node || typeof node.getBoundingClientRect !== 'function') return false;
      const sw = Number(node.scrollWidth);
      const cw = Number(node.clientWidth);
      return Number.isFinite(sw) && Number.isFinite(cw) && sw > cw + 1;
    }

    function hideViewNameTip() {
      if (viewNamePressTimer) {
        clearTimeout(viewNamePressTimer);
        viewNamePressTimer = null;
      }
      viewNameTipFromFocus = false;
      if (viewNameTipEl) {
        viewNameTipEl.hidden = true;
        viewNameTipEl.textContent = '';
      }
    }

    function showViewNameTip(target) {
      if (!isNameTruncated(target)) return;
      const text = String(target.textContent || '').trim();
      if (!text) return;
      if (!viewNameTipEl && typeof doc.createElement === 'function') {
        const tip = doc.createElement('div');
        tip.id = 'center-name-tip';
        tip.className = 'center-name-tip';
        tip.setAttribute('role', 'tooltip');
        tip.hidden = true;
        if (doc.body && typeof doc.body.appendChild === 'function') doc.body.appendChild(tip);
        viewNameTipEl = tip;
      }
      if (!viewNameTipEl) return;
      viewNameTipEl.textContent = text;
      viewNameTipEl.hidden = false;
      const rect = target.getBoundingClientRect();
      const vw = Number(win.innerWidth) || 0;
      const maxWidth = Math.min(260, vw ? vw - 16 : 260);
      let left = rect.left;
      if (vw) left = Math.max(8, Math.min(left, vw - maxWidth - 8));
      viewNameTipEl.style.left = `${Math.round(left)}px`;
      viewNameTipEl.style.top = `${Math.round(rect.bottom + 6)}px`;
      viewNameTipEl.style.maxWidth = `${Math.round(maxWidth)}px`;
    }

    function cancelViewNamePress() {
      if (viewNamePressTimer) {
        clearTimeout(viewNamePressTimer);
        viewNamePressTimer = null;
      }
    }

    function onViewNamePointerDown(event) {
      if (!viewEnabled) return;
      const target = event && event.target;
      if (!target || typeof target.closest !== 'function') return;
      const node = target.closest(NAME_TIP_SELECTOR);
      if (!node || !isNameTruncated(node)) return;
      cancelViewNamePress();
      viewNamePressTimer = setTimeout(() => {
        viewNamePressTimer = null;
        viewNameSuppressClick = true;
        viewNameTipFromFocus = false;
        showViewNameTip(node);
        setTimeout(() => {
          viewNameSuppressClick = false;
        }, 700);
      }, 450);
    }

    function onViewNameFocusIn(event) {
      if (!viewEnabled) return;
      const target = event && event.target;
      if (!target || typeof target.closest !== 'function') return;
      const node = target.closest(NAME_TIP_SELECTOR);
      if (node) {
        viewNameTipFromFocus = true;
        showViewNameTip(node);
      }
    }

    function onViewNameFocusOut() {
      if (viewEnabled) hideViewNameTip();
    }

    function onViewNameLongPressClick(event) {
      if (!viewNameSuppressClick) return;
      viewNameSuppressClick = false;
      if (event && typeof event.preventDefault === 'function') event.preventDefault();
      if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
    }

    function lockViewBodyOverflow() {
      if (savedViewBodyOverflow === null && doc.body && doc.body.style) {
        savedViewBodyOverflow = doc.body.style.overflow || '';
        doc.body.style.overflow = 'hidden';
      }
    }

    function restoreViewBodyOverflow() {
      if (savedViewBodyOverflow !== null && doc.body && doc.body.style) {
        doc.body.style.overflow = savedViewBodyOverflow;
        savedViewBodyOverflow = null;
      }
    }

    function focusViewTrigger() {
      const trigger = doc.getElementById('center-view-trigger');
      if (trigger && typeof trigger.focus === 'function') {
        trigger.focus({ preventScroll: true });
      }
    }

    function renderViewUi() {
      if (!viewEnabled) return;
      const menuScopeAllowed =
        uiState.scope === SCOPE_ATLAS ||
        uiState.scope === SCOPE_BASE ||
        uiState.scope === SCOPE_BOARD;
      if (!menuScopeAllowed) {
        if (uiState.viewMenuOpen) uiState.viewMenuOpen = false;
        if (uiState.viewEditor) closeViewEditor(false);
        if (refs.viewMenu) {
          refs.viewMenu.hidden = true;
          refs.viewMenu.innerHTML = '';
        }
        return;
      }
      if (refs.viewMenu) refs.viewMenu.hidden = false;
      const currentId = viewStore.getCurrentId();
      const defaultId = viewStore.getDefaultId();
      const menuOpen = Boolean(uiState.viewMenuOpen);
      const noticeParts = [];
      const storeNotice = viewStore.getNotice();
      if (storeNotice) noticeParts.push(storeNotice);
      if (!viewWarningsDismissed) {
        for (const w of viewStore.getWarnings()) {
          if (!noticeParts.includes(w)) noticeParts.push(w);
        }
      }
      if (refs.viewMenu) {
        const menuHtml = viewMod.renderViewMenuHtml({
          views: viewStore.listViews(),
          currentId,
          defaultId,
          open: menuOpen,
          contextText: viewContextText(),
          notice: menuOpen ? noticeParts.join(' ') : '',
        });
        const barHtml =
          !menuOpen && noticeParts.length
            ? `<div class="center-view-notice-bar" data-view-notice-bar="1"><span>${esc(noticeParts.join(' '))}</span><button type="button" class="center-view-notice-close" data-center-action="view-dismiss-notice" aria-label="关闭视图提示">×</button></div>`
            : '';
        refs.viewMenu.innerHTML = menuHtml + barHtml;
      }
      if (!refs.viewEditor) return;
      if (!uiState.viewEditor) {
        if (!refs.viewEditor.hidden || refs.viewEditor.innerHTML) {
          refs.viewEditor.hidden = true;
          refs.viewEditor.innerHTML = '';
          restoreViewBodyOverflow();
        }
        return;
      }
      refs.viewEditor.hidden = false;
      refs.viewEditor.innerHTML = viewMod.renderEditorHtml({
        draft: uiState.viewEditor,
        boardAllowed: viewBoardAllowed(),
        error: uiState.viewEditorError,
      });
      lockViewBodyOverflow();
      if (viewFocusEditorOnRender) {
        viewFocusEditorOnRender = false;
        const nameInput = doc.getElementById('center-view-name');
        if (nameInput && typeof nameInput.focus === 'function') {
          nameInput.focus({ preventScroll: true });
        }
      } else if (pendingViewFocusSelector) {
        const selector = pendingViewFocusSelector;
        pendingViewFocusSelector = '';
        if (typeof refs.viewEditor.querySelector === 'function') {
          const target = refs.viewEditor.querySelector(selector);
          if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
        }
      }
      pendingViewFocusSelector = '';
    }

    function openViewEditor(draft) {
      uiState.viewEditor = draft;
      uiState.viewEditorError = '';
      uiState.viewMenuOpen = false;
      viewFocusEditorOnRender = true;
      pendingViewFocusSelector = '';
      renderViewUi();
    }

    function closeViewEditor(restoreFocus = true) {
      uiState.viewEditor = null;
      uiState.viewEditorError = '';
      restoreViewBodyOverflow();
      renderViewUi();
      if (restoreFocus) focusViewTrigger();
    }

    function saveScrollPosition() {
      const y = Number(win.scrollY);
      let x = null;
      const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
      if (wrap && Number.isFinite(Number(wrap.scrollLeft))) x = Number(wrap.scrollLeft);
      return { y: Number.isFinite(y) ? y : 0, x };
    }

    function restoreScrollPosition(pos) {
      const y = typeof pos === 'number' ? pos : pos && pos.y;
      const x = pos && typeof pos === 'object' ? pos.x : null;
      if (Number.isFinite(y) && typeof win.scrollTo === 'function') win.scrollTo(0, y);
      if (x !== null) {
        const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
        if (wrap) {
          wrap.scrollLeft = x;
          updateViewScrollIndicators();
        }
      }
    }

    function afterActiveViewChanged(emitParams = true) {
      reconcileViewSort();
      uiState.viewMenuOpen = false;
      uiState.scrollHintDismissed = false;
      if (emitParams) ctx.emit();
      ctx.render();
    }

    function selectViewById(id) {
      const view = viewStore.selectView(id);
      if (!view) {
        viewStore.setNotice('所选视图不存在或已删除，已保留当前视图。');
        renderViewUi();
        return;
      }
      const y = saveScrollPosition();
      uiState.viewMenuOpen = false;
      afterActiveViewChanged(true);
      restoreScrollPosition(y);
      focusViewTrigger();
    }

    function buildBoardDynamicView(visibleRows) {
      if (!viewEnabled || currentViewModel().id === 'general') return undefined;
      const boardAllowed = viewBoardAllowed();
      const columns = currentViewModel().cols.map((fid) => {
        const f = viewMod.FIELD_MAP[fid];
        return {
          id: f.id,
          label: f.label,
          sortKey: f.sortKey,
          spark: Boolean(f.spark),
          sortable: isViewFieldSortable(fid),
          reason: f.spark
            ? '图形列（周分折线）不参与排序；选秀排名面板块仅显示文本占位，折线请到赛季模式图鉴/基础名单查看'
            : boardAllowed
              ? ''
              : '参考榜未授权，排序已禁用',
        };
      });
      const cellsByKey = {};
      for (const row of Array.isArray(visibleRows) ? visibleRows : []) {
        const map = {};
        for (const fid of currentViewModel().cols) {
          const info = computeViewField(fid, row);
          const f = viewMod.FIELD_MAP[fid];
          if (f && f.spark) {
            map[fid] = {
              text: info.html ? '见赛季列表' : '—',
              value: null,
              blocked: false,
              hint:
                info.hint ||
                '选秀排名面板以文本显示：周分折线请在赛季模式图鉴/基础名单查看（图形列不参与排序）',
            };
          } else {
            map[fid] = info;
          }
        }
        cellsByKey[row.espnId] = map;
      }
      return { id: currentViewModel().id, columns, cellsByKey };
    }

    function handleViewClick(action, hit) {
      if (!viewEnabled) return;
      if (action === 'view-menu-toggle') {
        uiState.viewMenuOpen = !uiState.viewMenuOpen;
        renderViewUi();
        return;
      }
      if (action === 'view-select') {
        selectViewById(String(hit.getAttribute('data-view-id') || ''));
        return;
      }
      if (action === 'view-new') {
        openViewEditor(viewStore.buildDraft(null));
        return;
      }
      if (action === 'view-edit') {
        const cur = currentViewModel();
        const draft = viewStore.buildDraft(cur.id);
        if (!draft.editId) draft.name = `${cur.name} 自定义`;
        openViewEditor(draft);
        return;
      }
      if (action === 'view-set-default-current') {
        const res = viewStore.setDefault(viewStore.getCurrentId());
        if (!res.ok) viewStore.setNotice(res.error);
        uiState.viewMenuOpen = false;
        renderViewUi();
        focusViewTrigger();
        return;
      }
      if (action === 'view-restore-general') {
        const y = saveScrollPosition();
        viewStore.restoreGeneral();
        uiState.viewEditor = null;
        uiState.viewMenuOpen = false;
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-delete-current') {
        const cur = currentViewModel();
        const res = viewStore.deleteView(cur.id);
        if (!res.ok) {
          viewStore.setNotice(res.error);
          renderViewUi();
          return;
        }
        const y = saveScrollPosition();
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-dismiss-notice') {
        viewStore.clearNotice();
        viewWarningsDismissed = true;
        renderViewUi();
        focusViewTrigger();
        return;
      }
      if (!uiState.viewEditor) return;
      const draft = uiState.viewEditor;
      if (action === 'view-cancel' || action === 'view-backdrop') {
        closeViewEditor(true);
        return;
      }
      if (action === 'view-locked-col') {
        const fid = String(hit.getAttribute('data-fixed-id') || '');
        uiState.viewEditorError = viewMod.fixedColLockReason(fid);
        pendingViewFocusSelector = `[data-center-action="view-locked-col"][data-fixed-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-toggle-field') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        if (viewMod.FIXED_COL_IDS.includes(fid)) {
          uiState.viewEditorError = viewMod.fixedColLockReason(fid);
          renderViewUi();
          return;
        }
        const idx = draft.cols.indexOf(fid);
        if (idx >= 0) draft.cols.splice(idx, 1);
        else if (viewMod.FIELD_MAP[fid]) draft.cols.push(fid);
        uiState.viewEditorError = '';
        pendingViewFocusSelector = `[data-center-action="view-toggle-field"][data-field-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-remove-field') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        const idx = draft.cols.indexOf(fid);
        if (idx >= 0) draft.cols.splice(idx, 1);
        uiState.viewEditorError = '';
        const nextFocusFid = draft.cols[Math.min(Math.max(idx, 0), draft.cols.length - 1)];
        pendingViewFocusSelector = nextFocusFid
          ? `[data-center-action="view-remove-field"][data-field-id="${nextFocusFid}"]`
          : '[data-center-action="view-toggle-field"]';
        renderViewUi();
        return;
      }
      if (action === 'view-move-up' || action === 'view-move-down') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        const idx = draft.cols.indexOf(fid);
        const nextIdx = idx + (action === 'view-move-up' ? -1 : 1);
        if (idx >= 0 && nextIdx >= 0 && nextIdx < draft.cols.length) {
          const copy = draft.cols.slice();
          copy[idx] = copy[nextIdx];
          copy[nextIdx] = fid;
          draft.cols = copy;
        }
        uiState.viewEditorError = '';
        const focusAction =
          action === 'view-move-up' && nextIdx <= 0
            ? 'view-move-down'
            : action === 'view-move-down' && nextIdx >= draft.cols.length - 1
              ? 'view-move-up'
              : action;
        pendingViewFocusSelector = `[data-center-action="${focusAction}"][data-field-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-save' || action === 'view-save-as') {
        const nameEl = doc.getElementById('center-view-name');
        if (nameEl) draft.name = String(nameEl.value ?? '');
        const res = viewStore.saveDraft(draft, action === 'view-save-as' ? 'saveAs' : 'save');
        if (!res.ok) {
          uiState.viewEditorError = res.error;
          pendingViewFocusSelector = '';
          renderViewUi();
          const input = doc.getElementById('center-view-name');
          if (input && typeof input.focus === 'function') input.focus({ preventScroll: true });
          return;
        }
        const y = saveScrollPosition();
        closeViewEditor(false);
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-delete-editor') {
        const editId = draft.editId;
        if (!editId) {
          uiState.viewEditorError =
            '内置视图或未保存的新视图不可删除；如需恢复标准列请使用「恢复综合信息」。';
          renderViewUi();
          return;
        }
        const res = viewStore.deleteView(editId);
        if (!res.ok) {
          uiState.viewEditorError = res.error;
          renderViewUi();
          return;
        }
        const y = saveScrollPosition();
        closeViewEditor(false);
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
      }
    }

    function moveDraftFieldTo(fromId, toId) {
      if (!uiState.viewEditor || fromId === toId) return;
      const cols = uiState.viewEditor.cols.slice();
      const fromIdx = cols.indexOf(fromId);
      if (fromIdx < 0) return;
      cols.splice(fromIdx, 1);
      const toIdx = cols.indexOf(toId);
      if (toIdx < 0) return;
      cols.splice(toIdx, 0, fromId);
      uiState.viewEditor.cols = cols;
      uiState.viewEditorError = '';
    }

    function onDragStart(event) {
      if (!viewEnabled || !uiState.viewEditor || !event?.target?.closest) return;
      const item = event.target.closest('[data-view-order-item]');
      if (!item) return;
      viewDragFieldId = String(item.getAttribute('data-field-id') || '');
      if (event.dataTransfer) {
        try {
          event.dataTransfer.setData('text/plain', viewDragFieldId);
          event.dataTransfer.effectAllowed = 'move';
        } catch (_err) {
          // 忽略部分测试桩的 dataTransfer 限制
        }
      }
    }

    function onDragOver(event) {
      if (!viewDragFieldId || !uiState.viewEditor || !event?.target?.closest) return;
      if (event.target.closest('[data-view-order-item]')) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
      }
    }

    function onDrop(event) {
      if (!viewDragFieldId || !uiState.viewEditor || !event?.target?.closest) return;
      const item = event.target.closest('[data-view-order-item]');
      if (!item) return;
      if (typeof event.preventDefault === 'function') event.preventDefault();
      const toId = String(item.getAttribute('data-field-id') || '');
      const movingId = viewDragFieldId;
      viewDragFieldId = '';
      moveDraftFieldTo(movingId, toId);
      pendingViewFocusSelector = `[data-center-action="view-move-up"][data-field-id="${movingId}"]`;
      renderViewUi();
    }

    function onDragEnd() {
      viewDragFieldId = '';
    }

    function isViewNameTipFromFocus() {
      return viewNameTipFromFocus;
    }

    function cleanup() {
      cancelViewNamePress();
      hideViewNameTip();
      restoreViewBodyOverflow();
    }

    return {
      viewTableActive,
      referenceDisplayAllowed,
      viewBoardAllowed,
      atlasDst,
      singlePosition,
      currentViewModel,
      currentViewNeedsWeekly,
      needsDst,
      isViewFieldSortable,
      viewFieldIdForSortKey,
      activeViewSortKeys,
      defaultViewSortForScope,
      defaultDirForViewKey,
      reconcileViewSort,
      getViewProfilesContext,
      viewProfileForRow,
      computeViewField,
      dynamicCellsForRow,
      sortViewMainRows,
      viewHeadMarkup,
      viewContextText,
      updateViewScrollIndicators,
      onTableViewportResize,
      hideViewNameTip,
      cancelViewNamePress,
      onViewNamePointerDown,
      onViewNameFocusIn,
      onViewNameFocusOut,
      onViewNameLongPressClick,
      focusViewTrigger,
      renderViewUi,
      openViewEditor,
      closeViewEditor,
      saveScrollPosition,
      restoreScrollPosition,
      afterActiveViewChanged,
      selectViewById,
      buildBoardDynamicView,
      handleViewClick,
      onDragStart,
      onDragOver,
      onDrop,
      onDragEnd,
      isViewNameTipFromFocus,
      cleanup,
    };
  }

  const api = { createViewsController };
  root.JFFLAtlasCenterListViews = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
