/* DOM event delegation, keyboard accessibility, and focus management controller for center-list. */
(function (root) {
  'use strict';

  function createEventsController(ctx) {
    const {
      ctrl,
      doc,
      rootEl,
      refs,
      uiState,
      followStore,
      viewEnabled,
      viewStore,
      boardMod,
      snakeMod,
      options,
      SCOPE_ATLAS,
      SCOPE_BASE,
      SCOPE_BOARD,
      SCOPE_RECAP,
      SCOPE_RANK,
      DEFAULT_RANGE,
      SNAKE_DEFAULT,
      SNAPSHOT_PAGE,
      defaultDirForScope,
      normalizeScope,
      normalizeDisplayRange,
      normalizeBaseFilter,
      normalizePositionsForScope,
      normalizeRecapLeague,
      normalizeRecapRound,
      normalizeRecapTeam,
      normalizeBidBound,
      normalizePriceSort,
      sortableKeysForScope,
      isPanelScope,
      defaultSortForScope,
      searchDelay,
      savedLeagueFilters,
      el,
    } = ctx;
    const win = ctx.rootGlobal || root;
    let searchTimer = null;
    const handledViewKeyEvents = typeof WeakSet === 'function' ? new WeakSet() : null;

    function focusSelectorFor(node) {
      if (!node || typeof node.getAttribute !== 'function') return null;
      const action = node.getAttribute('data-center-action');
      if (!action) return null;
      if (action === 'player') {
        const id = String(node.getAttribute('data-center-player-id') || '').replace(/["\\]/g, '');
        return id ? `[data-center-action="player"][data-center-player-id="${id}"]` : null;
      }
      const attrMap = {
        sort: 'data-center-sort-btn',
        pos: 'data-center-pos',
        subpos: 'data-center-subpos',
      };
      const attr = attrMap[action];
      if (!attr) return null;
      const val = String(node.getAttribute(attr) || '').replace(/["\\]/g, '');
      return val ? `[data-center-action="${action}"][${attr}="${val}"]` : null;
    }

    function captureBodyFocus() {
      const active = doc.activeElement;
      const body = refs.body;
      if (!active || !body || typeof body.contains !== 'function') return null;
      if (!body.contains(active)) return null;
      return focusSelectorFor(active);
    }

    function restoreBodyFocus(selector) {
      const body = refs.body;
      if (!selector || !body || typeof body.querySelector !== 'function') return;
      const active = doc.activeElement;
      if (
        active &&
        active !== doc.body &&
        active !== doc.documentElement &&
        typeof body.contains === 'function' &&
        body.contains(active)
      ) {
        return;
      }
      const next = body.querySelector(selector);
      if (next && typeof next.focus === 'function') next.focus({ preventScroll: true });
    }

    function dataSelector(node) {
      if (!node || typeof node.getAttribute !== 'function') return '';
      const escAttr = (v) => String(v ?? '').replace(/[\\"]/g, (ch) => `\\${ch}`);
      const action = node.getAttribute('data-center-action');
      if (!action || action === 'player') return '';
      for (const attr of [
        'data-center-pos',
        'data-center-subpos',
        'data-center-sort-btn',
        'data-center-scope',
        'data-center-base-filter',
      ]) {
        const val = node.getAttribute(attr);
        if (val) return `[data-center-action="${escAttr(action)}"][${attr}="${escAttr(val)}"]`;
      }
      return `[data-center-action="${escAttr(action)}"]`;
    }

    function refocus(origin, selector) {
      if (!selector || typeof rootEl.querySelector !== 'function') return;
      const active = doc.activeElement;
      if (!active || active !== origin) return;
      const next = rootEl.querySelector(selector);
      if (next && typeof next.focus === 'function') next.focus({ preventScroll: true });
    }

    function applyScopeChange(next) {
      uiState.scrollHintDismissed = false;
      const previousScope = uiState.scope;
      uiState.sharedDraft = false;
      uiState.scope = normalizeScope(next);
      uiState.viewMenuOpen = false;
      const sortKeys = viewEnabled ? ctx.activeViewSortKeys() : sortableKeysForScope(uiState.scope);
      if (!sortKeys.includes(uiState.sortKey)) {
        const fallback = viewEnabled
          ? ctx.defaultViewSortForScope(uiState.scope)
          : defaultSortForScope(uiState.scope);
        uiState.sortKey = fallback.key;
        uiState.sortDir = fallback.dir;
      }
      // 共用位置筛选跨模式保留（不可用于新范围的 D/ST 等由 normalize 剔除）
      uiState.positions = normalizePositionsForScope(uiState.positions, uiState.scope);
      uiState.subPos = 'ALL';
      uiState.selectedBaseKey = '';
      uiState.followNotice = '';
      uiState.recapDetailKey = '';
      uiState.boardDetailEspn = '';
      if (uiState.scope !== SCOPE_BOARD) {
        uiState.boardNotice = '';
        uiState.conflictAction = null;
      }
      if (
        isPanelScope(uiState.scope) &&
        uiState.scope !== SCOPE_BOARD &&
        !isPanelScope(previousScope)
      ) {
        uiState.team = 'ALL';
      }
      if (uiState.scope !== SCOPE_BASE) uiState.baseFilter = 'all';
    }

    function onClick(event) {
      const target = event?.target;
      const boardHit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-board-action]')
          : null;
      if (boardHit) {
        ctx.handleBoardClick(boardHit, event);
        return;
      }
      const hit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-center-action]')
          : null;
      if (!hit) return;
      const action = hit.getAttribute('data-center-action');
      if (action === 'fixture') {
        const output = hit.closest('td')?.querySelector('.fixture-info');
        if (output) output.textContent = hit.getAttribute('aria-label');
        return;
      }
      if (action === 'parts-fold') {
        const curPos = ctx.singlePosition();
        ctx.setExpandedPosition(ctx.getExpandedPosition() === curPos ? '' : curPos);
        ctx.reconcileViewSort();
        ctx.render();
        rootEl
          .querySelector?.('[data-center-action="parts-fold"]')
          ?.focus?.({ preventScroll: true });
        return;
      }
      if (action && action.indexOf('weekly-') === 0) {
        if (ctx.handleWeekClick(action, hit)) return;
      }
      if (viewEnabled && action && action.indexOf('view-') === 0) {
        ctx.handleViewClick(action, hit);
        return;
      }
      if (action === 'player') {
        const id = hit.getAttribute('data-center-player-id') || '';
        if (typeof options.onPlayerNavigate === 'function')
          options.onPlayerNavigate(
            id,
            {
              viewId: viewStore?.getCurrentId(),
              sortKey: uiState.sortKey,
              sortDir: uiState.sortDir,
              offset: refs.tableWrap?.scrollLeft || 0,
              material: !!el('center-material')?.open,
              candidates: Array.from(
                refs.body?.querySelectorAll?.('a.center-player-link[data-center-player-id]') || [],
                (a) => a.getAttribute('data-center-player-id')
              ),
            },
            event,
            hit
          );
        return;
      }
      const selector = dataSelector(hit);
      if (action === 'base-detail') {
        uiState.selectedBaseKey = String(hit.getAttribute('data-center-player-id') || '');
        uiState.followNotice = '';
        ctx.render();
        return;
      }
      if (action === 'close-base-detail') {
        uiState.selectedBaseKey = '';
        uiState.followNotice = '';
        ctx.render();
        return;
      }
      if (action === 'toggle-follow') {
        const key = String(hit.getAttribute('data-base-key') || '');
        const info = {
          name: hit.getAttribute('data-name') || '',
          position: hit.getAttribute('data-pos') || '',
        };
        if (followStore && key) {
          const list = followStore.toggleFollow(key, info);
          uiState.followNotice = list.includes(key) ? '已加入关注' : '已取消关注';
        }
        ctx.render();
        return;
      }
      if (
        action === 'toggle-compare' ||
        action === 'compare-check' ||
        action === 'remove-compare'
      ) {
        const key = String(hit.getAttribute('data-base-key') || '');
        const info = {
          name: hit.getAttribute('data-name') || '',
          position: hit.getAttribute('data-pos') || '',
        };
        ctx.handleCompareToggleAction(key, info, {
          hit,
          forceRemove: action === 'remove-compare',
        });
        return;
      }
      if (action === 'compare-toggle') {
        uiState.compareOpen = !uiState.compareOpen;
        uiState.compareNotice = '';
        ctx.render();
        return;
      }
      if (action === 'close-compare') {
        uiState.compareOpen = false;
        ctx.render();
        if (refs.compareToggle && typeof refs.compareToggle.focus === 'function') {
          refs.compareToggle.focus({ preventScroll: true });
        }
        return;
      }
      if (action === 'start-compare') {
        ctx.openComparePanel(hit);
        return;
      }
      if (action === 'close-compare-panel') {
        ctx.closeComparePanel();
        return;
      }
      if (action === 'back-to-select') {
        ctx.closeComparePanel({ toSelect: true });
        return;
      }
      if (action === 'clear-compare') {
        if (followStore) {
          followStore.clearCompare();
          uiState.compareNotice = '';
          uiState.followNotice = '已清空对比';
        }
        ctx.render();
        return;
      }
      if (action === 'mode') {
        const mode = String(hit.getAttribute('data-center-mode') || '').trim();
        if (viewEnabled && (mode === 'season' || mode === 'draft')) {
          ctx.switchShared(mode === 'draft');
          return;
        }
        let next = uiState.scope;
        if (mode === 'season') next = isPanelScope(uiState.scope) ? SCOPE_ATLAS : uiState.scope;
        else if (mode === 'draft') next = isPanelScope(uiState.scope) ? uiState.scope : SCOPE_BOARD;
        if (next === uiState.scope) return;
        applyScopeChange(next);
        ctx.emit();
        ctx.render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        return;
      }
      if (action === 'recap-detail') {
        uiState.recapDetailKey =
          String(hit.getAttribute('data-recap-key') || '') ||
          `event:${String(hit.getAttribute('data-recap-detail') || '')}`;
        ctx.render();
        return;
      }
      if (action === 'close-recap-detail') {
        uiState.recapDetailKey = '';
        ctx.render();
        return;
      }
      if (action === 'recap-league') {
        const nextLeague = normalizeRecapLeague(hit.getAttribute('data-recap-league'));
        if (nextLeague !== uiState.league) {
          savedLeagueFilters[uiState.league] = {
            round: uiState.round,
            recapTeam: uiState.recapTeam,
            recapHighlight: uiState.recapHighlight,
            bidMin: uiState.bidMin,
            bidMax: uiState.bidMax,
            priceSort: uiState.priceSort,
            positions: [...uiState.positions],
          };
          const restored = savedLeagueFilters[nextLeague] || {};
          uiState.league = nextLeague;
          uiState.round = normalizeRecapRound(restored.round);
          uiState.recapTeam = normalizeRecapTeam(restored.recapTeam);
          uiState.recapHighlight = normalizeRecapTeam(restored.recapHighlight);
          uiState.bidMin = normalizeBidBound(restored.bidMin);
          uiState.bidMax = normalizeBidBound(restored.bidMax);
          uiState.priceSort = normalizePriceSort(restored.priceSort);
          uiState.recapDetailKey = '';
          // 轮次/成交价等专属条件按联盟分别记忆；共用搜索与位置保留（新联盟无记忆位置时保留共用值）
          if (Array.isArray(restored.positions) && restored.positions.length)
            uiState.positions = normalizePositionsForScope(restored.positions, uiState.scope);
          ctx.emit();
          ctx.render();
        }
        return;
      }
      if (action === 'recap-price-sort') {
        uiState.priceSort = normalizePriceSort(hit.getAttribute('data-recap-sort'));
        ctx.emit();
        ctx.render();
        return;
      }
      if (action === 'range') {
        uiState.range = normalizeDisplayRange(hit.getAttribute('data-center-range'));
        ctx.emit();
        ctx.render();
        return;
      }
      if (action === 'sort') {
        const key = hit.getAttribute('data-center-sort-btn');
        const allowedSortKeys = viewEnabled
          ? ctx.activeViewSortKeys()
          : sortableKeysForScope(uiState.scope);
        if (!allowedSortKeys.includes(key)) return;
        if (uiState.sortKey === key) uiState.sortDir = uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          uiState.sortKey = key;
          uiState.sortDir = viewEnabled
            ? ctx.defaultDirForViewKey(key)
            : defaultDirForScope(uiState.scope, key) || 'asc';
        }
        ctx.emit();
        ctx.render();
        refocus(hit, selector);
        return;
      }
      if (action === 'scope') {
        const next = normalizeScope(hit.getAttribute('data-center-scope'));
        if (next === SCOPE_ATLAS && isPanelScope(uiState.scope) && viewEnabled) {
          ctx.switchShared(true);
          return;
        }
        if (next === uiState.scope) return;
        applyScopeChange(next);
        ctx.emit();
        ctx.render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        refocus(hit, selector);
        return;
      }
      if (action === 'base-filter') {
        const next = normalizeBaseFilter(hit.getAttribute('data-center-base-filter'));
        if (next === uiState.baseFilter && !ctx.atlasDst()) return;
        if (uiState.scope === SCOPE_ATLAS) {
          if (next === 'dst' || ctx.atlasDst()) {
            uiState.positions = [];
            uiState.subPos = 'ALL';
          }
          uiState.selectedBaseKey = '';
        }
        uiState.baseFilter = next;
        if (viewEnabled) ctx.reconcileViewSort();
        ctx.emit();
        ctx.render();
        refocus(hit, selector);
        return;
      }
      if (action === 'pos') {
        ctx.setExpandedPosition('');
        const pos = String(hit.getAttribute('data-center-pos') || 'ALL').toUpperCase();
        if (ctx.atlasDst() && pos !== 'D/ST') uiState.positions = [];
        if (uiState.scope === SCOPE_ATLAS && (pos === 'D/ST' || uiState.baseFilter === 'dst'))
          uiState.baseFilter = 'all';
        if (pos === 'ALL') uiState.positions = [];
        else if (uiState.positions.includes(pos))
          uiState.positions = uiState.positions.filter((item) => item !== pos);
        else
          uiState.positions = normalizePositionsForScope(
            [...uiState.positions, pos],
            uiState.scope
          );
        uiState.subPos = 'ALL';
        if (viewEnabled) ctx.reconcileViewSort();
        ctx.emit();
        ctx.render();
        refocus(hit, selector);
        return;
      }
      if (action === 'subpos') {
        const sub = String(hit.getAttribute('data-center-subpos') || 'ALL').toUpperCase();
        uiState.subPos = sub === 'ALL' || uiState.subPos === sub ? 'ALL' : sub;
        ctx.emit();
        ctx.render();
        refocus(hit, selector);
        return;
      }
      if (action === 'clear-search') {
        uiState.query = '';
        if (refs.search) refs.search.value = '';
        ctx.emit();
        ctx.render();
        return;
      }
      if (action === 'clear-all') {
        uiState.positions = [];
        uiState.subPos = 'ALL';
        uiState.eligibility = [];
        uiState.team = 'ALL';
        uiState.query = '';
        uiState.baseFilter = 'all';
        uiState.range = DEFAULT_RANGE;
        uiState.priceSort = '';
        uiState.round = '';
        uiState.recapTeam = '';
        uiState.recapHighlight = '';
        uiState.bidMin = null;
        uiState.bidMax = null;
        uiState.recapDetailKey = '';
        uiState.snake = { ...SNAKE_DEFAULT };
        uiState.boardRange = boardMod ? boardMod.BOARD_DEFAULT_RANGE : 400;
        uiState.boardRefRound = 'ALL';
        uiState.boardByeWeek = null;
        uiState.boardFollowOnly = false;
        uiState.boardDetailEspn = '';
        uiState.boardNotice = '';
        uiState.conflictAction = null;
        uiState.selectedBaseKey = '';
        uiState.followNotice = '';
        if (refs.search) refs.search.value = '';
        if (refs.team) refs.team.value = 'ALL';
        ctx.emit();
        ctx.render();
        return;
      }
      if (action === 'retry') {
        if (typeof options.onRetry === 'function') options.onRetry();
        return;
      }
      if (action === 'retry-base') {
        if (typeof options.onRetryBase === 'function') options.onRetryBase();
      }
      if (action === 'retry-recap') {
        if (typeof options.onRetryRecap === 'function') options.onRetryRecap(uiState.league);
      }
      if (action === 'retry-snapshot') {
        if (typeof options.onRetrySnapshot === 'function') options.onRetrySnapshot();
      }
    }

    function onInput(event) {
      if (
        viewEnabled &&
        uiState.viewEditor &&
        event?.target &&
        typeof event.target.getAttribute === 'function' &&
        event.target.getAttribute('data-view-name-input')
      ) {
        uiState.viewEditor.name = String(event.target.value ?? '');
        return;
      }
      if (!refs.search || event?.target !== refs.search) return;
      const value = String(refs.search.value ?? '');
      const apply = () => {
        searchTimer = null;
        if (uiState.query === value) return;
        uiState.query = value;
        ctx.emit();
        ctx.render();
      };
      if (searchTimer) clearTimeout(searchTimer);
      if (searchDelay <= 0) apply();
      else searchTimer = setTimeout(apply, searchDelay);
    }

    function onChange(event) {
      const target = event?.target;
      if (
        viewEnabled &&
        uiState.viewEditor &&
        target &&
        typeof target.getAttribute === 'function' &&
        target.getAttribute('data-view-default-input')
      ) {
        uiState.viewEditor.isDefault = Boolean(target.checked);
        return;
      }
      if (refs.team && target === refs.team) {
        const team = String(refs.team.value || 'ALL').toUpperCase();
        if (team === uiState.team) return;
        uiState.team = team;
        ctx.emit();
        ctx.render();
        return;
      }
      if (!target || typeof target.getAttribute !== 'function') return;
      const boardSnakeField = target.getAttribute('data-board-snake');
      if (boardSnakeField && snakeMod) {
        const res = snakeMod.validateSnakePatch(
          { [boardSnakeField]: String(target.value ?? '').trim() },
          uiState.snakeDraft
        );
        if (!res.ok) {
          uiState.snakeError = res.error || '输入不合法，已拒绝修改';
          ctx.render();
          return;
        }
        uiState.snakeDraft = res.settings;
        uiState.snakeError = '';
        uiState.focusedBoardRound = null;
        uiState.focusedBoardPick = null;
        uiState.boardNotice = res.clampedSlot
          ? `联盟人数减少，个人顺位已自动收至第 ${res.settings.teams} 位（原超界顺位不再保留）。`
          : '';
        uiState.conflictAction = null;
        ctx.persistBoardPrefs();
        ctx.emit();
        ctx.render();
        if (
          !uiState.sharedDraft &&
          uiState.sortKey === 'rank' &&
          !uiState.query &&
          !uiState.positions.length &&
          uiState.team === 'ALL' &&
          uiState.boardRefRound === 'ALL' &&
          !uiState.boardByeWeek &&
          !uiState.boardFollowOnly &&
          uiState.snakeDraft.jump <= uiState.snakeDraft.rounds
        ) {
          ctx.performBoardJump(uiState.snakeDraft.jump || 1, { forceRank: true, keepNotice: true });
        }
        return;
      }
      const boardFilter = target.getAttribute('data-board-filter');
      if (boardFilter && boardMod) {
        if (boardFilter === 'refRound') {
          uiState.boardRefRound = boardMod.normalizeBoardRefRound(target.value);
        } else if (boardFilter === 'byeWeek') {
          const w = Number(String(target.value || '').trim());
          uiState.boardByeWeek = Number.isInteger(w) && w > 0 ? w : null;
        } else return;
        ctx.emit();
        ctx.render();
        return;
      }
      const snakeField = target.getAttribute('data-snake-field');
      if (snakeField && ['teams', 'slot', 'rounds', 'jump'].includes(snakeField)) {
        const raw = String(target.value ?? '').trim();
        const num = raw === '' ? '' : Number(raw);
        uiState.snake = { ...uiState.snake, [snakeField]: num };
        ctx.emit();
        ctx.render();
        return;
      }
      const filter = target.getAttribute('data-recap-filter');
      if (!filter) return;
      const value = String(target.value ?? '').trim();
      if (filter === 'round') {
        uiState.round = normalizeRecapRound(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'position') {
        const pos = value.toUpperCase();
        uiState.positions = pos ? normalizePositionsForScope([pos], SCOPE_RECAP) : [];
        uiState.recapDetailKey = '';
      } else if (filter === 'team') {
        uiState.recapTeam = normalizeRecapTeam(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'highlightTeam') {
        uiState.recapHighlight = normalizeRecapTeam(value);
      } else if (filter === 'bidMin') {
        uiState.bidMin = normalizeBidBound(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'bidMax') {
        uiState.bidMax = normalizeBidBound(value);
        uiState.recapDetailKey = '';
      } else {
        return;
      }
      ctx.emit();
      ctx.render();
    }

    function onScroll() {
      if (viewEnabled && !ctx.isViewNameTipFromFocus()) ctx.hideViewNameTip();
      if (uiState.scope === SCOPE_BOARD) {
        const latestReference = ctx.getLatestReference();
        if (!boardMod || !ctx.referenceDisplayAllowed(latestReference.doc)) return;
        if (uiState.boardLimit >= ctrl.boardFilteredTotal) return;
        const docEl = win.document && win.document.documentElement;
        if (!docEl || !Number.isFinite(Number(win.innerHeight))) return;
        const y = Number(win.scrollY) || 0;
        if (y + Number(win.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
          uiState.boardLimit += boardMod.BOARD_PAGE;
          ctx.render();
        }
        return;
      }
      if (uiState.scope !== SCOPE_RANK || !uiState.snapshotLimit) return;
      const latestSnapshot = ctx.getLatestSnapshot();
      const sDoc = latestSnapshot && latestSnapshot.status === 'ready' ? latestSnapshot.doc : null;
      if (!sDoc || sDoc.state !== 'ok' || !Array.isArray(sDoc.rows)) return;
      const totalRows = sDoc.rows.length;
      if (uiState.snapshotLimit >= totalRows) return;
      const docEl = win.document && win.document.documentElement;
      if (!docEl || !Number.isFinite(Number(win.innerHeight))) return;
      const y = Number(win.scrollY) || 0;
      if (y + Number(win.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
        uiState.snapshotLimit += SNAPSHOT_PAGE;
        ctx.render();
      }
    }

    function trapTabInContainer(container, event) {
      if (!container || typeof container.querySelectorAll !== 'function') return;
      const focusables = container.querySelectorAll(
        'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusables || !focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = doc.activeElement;
      if (event.shiftKey && (active === first || active === container)) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!event.shiftKey && active === last) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        first.focus({ preventScroll: true });
      }
    }

    function focusMenuItemRelative(delta) {
      if (!refs.viewMenu || typeof refs.viewMenu.querySelectorAll !== 'function') return;
      const items = refs.viewMenu.querySelectorAll('[role="menuitemradio"], .center-view-action');
      if (!items || !items.length) return;
      let idx = -1;
      for (let i = 0; i < items.length; i += 1) {
        if (items[i] === doc.activeElement) {
          idx = i;
          break;
        }
      }
      const next =
        idx < 0 ? (delta > 0 ? 0 : items.length - 1) : (idx + delta + items.length) % items.length;
      if (typeof items[next].focus === 'function') items[next].focus({ preventScroll: true });
    }

    function onKeydown(event) {
      if (uiState.weekDialog) {
        if (!event) return;
        if (handledViewKeyEvents) {
          if (handledViewKeyEvents.has(event)) return;
          handledViewKeyEvents.add(event);
        }
        if (event.key === 'Escape') {
          if (typeof event.preventDefault === 'function') event.preventDefault();
          if (typeof event.stopPropagation === 'function') event.stopPropagation();
          ctx.closeWeekDialog(true);
          return;
        }
        if (event.key === 'Tab') {
          trapTabInContainer(refs.weekDialog, event);
          return;
        }
        return;
      }
      if (viewEnabled && event) {
        if (handledViewKeyEvents && handledViewKeyEvents.has(event)) return;
        if (uiState.viewEditor) {
          if (handledViewKeyEvents) handledViewKeyEvents.add(event);
          if (event.key === 'Escape') {
            if (typeof event.preventDefault === 'function') event.preventDefault();
            if (typeof event.stopPropagation === 'function') event.stopPropagation();
            ctx.closeViewEditor(true);
            return;
          }
          if (event.key === 'Tab') trapTabInContainer(refs.viewEditor, event);
          return;
        }
        if (uiState.viewMenuOpen && !uiState.comparePanelOpen) {
          if (event.key === 'Escape') {
            if (handledViewKeyEvents) handledViewKeyEvents.add(event);
            if (typeof event.preventDefault === 'function') event.preventDefault();
            if (typeof event.stopPropagation === 'function') event.stopPropagation();
            uiState.viewMenuOpen = false;
            ctx.renderViewUi();
            ctx.focusViewTrigger();
            return;
          }
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            if (handledViewKeyEvents) handledViewKeyEvents.add(event);
            if (typeof event.preventDefault === 'function') event.preventDefault();
            focusMenuItemRelative(event.key === 'ArrowDown' ? 1 : -1);
            return;
          }
        }
        if (
          !uiState.viewMenuOpen &&
          event.key === 'ArrowDown' &&
          event.target &&
          event.target.id === 'center-view-trigger'
        ) {
          if (handledViewKeyEvents) handledViewKeyEvents.add(event);
          if (typeof event.preventDefault === 'function') event.preventDefault();
          uiState.viewMenuOpen = true;
          ctx.renderViewUi();
          focusMenuItemRelative(1);
          return;
        }
      }
      if (!uiState.comparePanelOpen) return;
      if (event && event.key === 'Escape') {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        if (typeof event.stopPropagation === 'function') event.stopPropagation();
        ctx.closeComparePanel();
        return;
      }
      if (!event || event.key !== 'Tab' || !refs.comparePanel) return;
      if (typeof refs.comparePanel.querySelectorAll !== 'function') return;
      const focusables = refs.comparePanel.querySelectorAll(
        'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusables || !focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = doc.activeElement;
      if (event.shiftKey && active === first) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!event.shiftKey && active === last) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        first.focus({ preventScroll: true });
      }
    }

    function onDocClick(event) {
      if (!viewEnabled || !uiState.viewMenuOpen) return;
      const target = event ? event.target : null;
      if (target && typeof target.closest === 'function') {
        if (
          target.closest('#center-view-menu') ||
          (target.closest('[data-center-action]') &&
            String(
              target.closest('[data-center-action]').getAttribute('data-center-action') || ''
            ).indexOf('view-') === 0)
        ) {
          return;
        }
      }
      const host = refs.viewMenu;
      const inside =
        host &&
        ((typeof host.contains === 'function' && host.contains(target)) ||
          (target &&
            typeof target.closest === 'function' &&
            Boolean(target.closest('#center-view-menu'))));
      if (!inside) {
        uiState.viewMenuOpen = false;
        ctx.renderViewUi();
      }
    }

    function cleanup() {
      if (searchTimer) {
        clearTimeout(searchTimer);
        searchTimer = null;
      }
    }

    return {
      captureBodyFocus,
      restoreBodyFocus,
      applyScopeChange,
      onClick,
      onInput,
      onChange,
      onScroll,
      onKeydown,
      onDocClick,
      cleanup,
    };
  }

  const api = { createEventsController };
  root.JFFLAtlasCenterListEvents = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
