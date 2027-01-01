/* JFFL Player Data Center · WB-01 basic read-only player list (trial view enabled by center=1). */
(function (root) {
  'use strict';

  const u = root.JFFLUtils || {};
  const esc =
    u.esc ||
    ((v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
      ));
  const identity =
    root.JFFLAtlasCenterIdentity ||
    (typeof require === 'function' ? require('./center-identity.js') : null);
  const baseMod =
    root.JFFLAtlasCenterBase ||
    (typeof require === 'function' ? require('./center-base.js') : null);
  const rangeMod =
    root.JFFLAtlasCenterRange ||
    (typeof require === 'function' ? require('./center-range.js') : null);
  const followMod =
    root.JFFLAtlasCenterFollow ||
    (typeof require === 'function' ? require('./center-follow.js') : null);
  const recapMod =
    root.JFFLAtlasCenterRecap ||
    (typeof require === 'function' ? require('./center-recap.js') : null);
  const snakeMod =
    root.JFFLAtlasCenterSnake ||
    (typeof require === 'function' ? require('./center-snake.js') : null);
  const boardMod =
    root.JFFLAtlasCenterBoard ||
    (typeof require === 'function' ? require('./center-board.js') : null);
  const compareMod =
    root.JFFLAtlasCenterCompare ||
    (typeof require === 'function' ? require('./center-compare.js') : null);
  const weeklyMod =
    root.JFFLAtlasCenterWeekly ||
    (typeof require === 'function' ? require('./center-weekly.js') : null);
  const weeklyCtrlMod =
    root.JFFLAtlasCenterListWeekly ||
    (typeof require === 'function' ? require('./center-list-weekly.js') : null);
  const compareCtrlMod =
    root.JFFLAtlasCenterListCompare ||
    (typeof require === 'function' ? require('./center-list-compare.js') : null);
  const boardCtrlMod =
    root.JFFLAtlasCenterListBoard ||
    (typeof require === 'function' ? require('./center-list-board.js') : null);
  const viewsCtrlMod =
    root.JFFLAtlasCenterListViews ||
    (typeof require === 'function' ? require('./center-list-views.js') : null);
  const eventsCtrlMod =
    root.JFFLAtlasCenterListEvents ||
    (typeof require === 'function' ? require('./center-list-events.js') : null);

  const modelMod =
    root.JFFLAtlasCenterListModel ||
    (typeof require === 'function' ? require('./center-list-model.js') : null);
  const renderMod =
    root.JFFLAtlasCenterListRender ||
    (typeof require === 'function' ? require('./center-list-render.js') : null);
  const {
    POS_ORDER,
    SUBPOS_ORDER,
    COLUMNS,
    DEFAULT_SORT,
    SCOPE_ATLAS,
    SCOPE_BASE,
    SCOPE_BOARD,
    SCOPE_RECAP,
    SCOPE_RANK,
    PANEL_SCOPES,
    BOARD_SORT_KEYS,
    BOARD_DEFAULT_SORT,
    DEFAULT_RANGE,
    BASE_POS_ORDER,
    BASE_COLUMNS,
    BASE_DEFAULT_SORT,
    SNAKE_DEFAULT,
    SNAPSHOT_PAGE,
    normalizeScope,
    isPanelScope,
    normalizeRecapLeague,
    normalizePriceSort,
    normalizeDisplayRange,
    normalizeBaseFilter,
    normalizeRecapRound,
    normalizeRecapTeam,
    normalizeBidBound,
    normalizeSnakeState,
    columnsForScope,
    sortableKeysForScope,
    defaultSortForScope,
    defaultDirForScope,
    normalizePositionsForScope,
    normalizeText,
    searchExtras,
    normalizePositions,
    normalizeEligibilityCodes,
    entityStatus,
    entityStateLabel,
    buildByeMap,
    buildCenterRows,
    rankComparator,
    applyCompetitionRanks,
    assignRanks,
    subPosApplicable,
    filterCenterRows,
    idCompare,
    sortCenterRows,
    weeksLabel,
    leagueDisplayName,
    rulesStatusText,
    summaryText,
    parseCenterState,
    centerParamsFor,
  } = modelMod;
  const {
    baseHeadMarkup,
    dstBadge,
    dstNameMarkup,
    renderBaseRowMarkup,
    renderAtlasSourcesMarkup,
    renderBaseSourcesMarkup,
    renderRowMarkup,
  } = renderMod;

  const safeLocalStorage = (
    typeof require === 'function' ? require('../shared/utils.js') : root.JFFLUtils
  ).safeLocalStorage;

  function createCenterList(options = {}) {
    const rootEl = options.root;
    if (!rootEl || typeof rootEl.addEventListener !== 'function') return null;
    const doc = rootEl.ownerDocument || (typeof document !== 'undefined' ? document : null);
    if (!doc || typeof doc.getElementById !== 'function') return null;

    const el = (id) => doc.getElementById(id);
    const refs = {
      status: el('center-status'),
      summary: el('center-summary'),
      search: el('center-search'),
      team: el('center-team'),
      clearSearch: el('center-clear-search'),
      clearAll: el('center-clear-all'),
      scopeTabs: el('center-scope-tabs'),
      baseFilters: el('center-base-filters'),
      sources: el('center-sources-body'),
      headRow: el('center-head-row'),
      posTabs: el('center-pos-tabs'),
      subPos: el('center-subpos-pills'),
      highlightNote: el('center-highlight-note'),
      error: el('center-error'),
      body: el('center-body'),
      tableWrap: el('center-table-wrap'),
      recapPanel: el('center-recap-panel'),
      draftSetup: el('center-draft-setup'),
      baseDetail: el('center-base-detail'),
      compareTray: el('center-compare-tray'),
      compareToggle: el('center-compare-toggle'),
      comparePanel: el('center-compare-panel'),
      viewMenu: el('center-view-menu'),
      viewEditor: el('center-view-editor'),
      weeklyStatus: el('center-weekly-status'),
      weekDialog: el('center-week-dialog'),
      scrollHint: el('center-scroll-hint'),
      th: {},
      arrow: {},
    };
    for (const col of COLUMNS) {
      refs.th[col.key] = el(`center-th-${col.key}`);
      refs.arrow[col.key] = el(`center-arrow-${col.key}`);
    }
    const atlasHeadMarkup = refs.headRow ? refs.headRow.innerHTML : '';
    let baseHeadApplied = false;

    const initial = options.initial || {};
    const initialScope = normalizeScope(initial.scope);
    const initialSortKeys = sortableKeysForScope(initialScope);
    const initialKey = initialSortKeys.includes(initial.sortKey)
      ? initial.sortKey
      : defaultSortForScope(initialScope).key;
    const uiState = {
      scope: initialScope,
      sharedDraft: Boolean(initial.sharedDraft && initialScope === SCOPE_ATLAS),
      snakeDraftFromUrl: Boolean(initial.snakeDraftFromUrl),
      positions: normalizePositionsForScope(initial.positions, initialScope),
      team: String(initial.team || 'ALL').toUpperCase(),
      query: String(initial.query ?? ''),
      subPos: 'ALL',
      eligibility:
        initialScope === SCOPE_BASE ? [] : normalizeEligibilityCodes(initial.eligibility),
      sortKey: initialKey,
      sortDir:
        initial.sortDir === 'asc' || initial.sortDir === 'desc'
          ? initial.sortDir
          : defaultDirForScope(initialScope, initialKey),
      baseFilter: normalizeBaseFilter(initial.baseFilter),
      league: normalizeRecapLeague(initial.league),
      priceSort: normalizePriceSort(initial.priceSort),
      range: normalizeDisplayRange(initial.range),
      round: normalizeRecapRound(initial.round),
      recapTeam: normalizeRecapTeam(initial.recapTeam),
      recapHighlight: normalizeRecapTeam(initial.recapHighlight),
      bidMin: normalizeBidBound(initial.bidMin),
      bidMax: normalizeBidBound(initial.bidMax),
      snake: normalizeSnakeState(initial.snake),
      boardRange: boardMod ? boardMod.normalizeBoardRange(initial.boardRange) : 400,
      boardRefRound: boardMod ? boardMod.normalizeBoardRefRound(initial.boardRefRound) : 'ALL',
      boardByeWeek:
        Number.isInteger(Number(initial.boardByeWeek)) && Number(initial.boardByeWeek) > 0
          ? Number(initial.boardByeWeek)
          : null,
      boardFollowOnly: Boolean(initial.boardFollowOnly),
      boardLimit: boardMod ? boardMod.BOARD_PAGE : 120,
      boardDetailEspn: '',
      snakeDraft: snakeMod
        ? snakeMod.normalizeSnakeSettings(initial.snakeDraft)
        : { teams: 16, slot: 10, rounds: 21, jump: 1 },
      draftSettingsOpen: false,
      snakeError: '',
      boardNotice: '',
      conflictAction: null,
      focusedBoardRound: null,
      focusedBoardPick: null,
      compareOpen: false,
      comparePanelOpen: false,
      compareNotice: '',
      recapDetailKey: '',
      snapshotLimit: SNAPSHOT_PAGE,
      selectedBaseKey: '',
      followNotice: '',
      highlight:
        initial.highlight && typeof initial.highlight === 'object' ? initial.highlight : null,
      weekDialog: null,
    };

    let latestModel = null;
    let latestBase = { status: 'idle', doc: null, error: null };
    let latestRecap = { status: 'idle', doc: null, error: null };
    let latestSnapshot = { status: 'idle', doc: null, error: null };
    let latestReference = { status: 'idle', doc: null, error: null };
    // WB-08：周分文档仅按需加载（首次进入含周字段视图时触发）；按 sig 缓存/丢弃旧响应。
    const ctrl = {
      latestWeekly: {
        status: 'idle',
        doc: null,
        error: null,
        reason: '',
        sig: '',
        key: '',
      },
      weeklyToken: 0,
      weekDialogSavedBodyOverflow: null,
      pendingWeekFocusSelector: '',
      boardPrefsHydratedFor: '',
      boardSig: '',
      boardAutoJumpDone: false,
      boardFilteredTotal: 0,
      latestBoardEnriched: [],
      compareColorSlots: {},
      compareReturnView: null,
      compareCtxInputs: null,
      compareCtxValue: null,
      savedBodyOverflow: null,
      panelFocusPending: false,
    };
    let baseModel = null;
    let baseDocRef = null;
    const injectedStorage = options.storage !== undefined ? options.storage : safeLocalStorage();
    const followStore = followMod ? followMod.createFollowStore(injectedStorage) : null;
    // WB-07：仅当显式传入 options.viewModule 时启用信息视图；旧调用与旧单测完全保持原列结构。
    const viewMod =
      options.viewModule && typeof options.viewModule.createViewStore === 'function'
        ? options.viewModule
        : null;
    const viewEnabled = Boolean(viewMod);
    const viewStore = viewEnabled
      ? viewMod.createViewStore(
          options.viewStorage !== undefined ? options.viewStorage : injectedStorage
        )
      : null;
    if (viewEnabled) {
      if (initial.resume?.viewId) {
        viewStore.selectView(initial.resume.viewId);
        uiState.sortKey = initial.resume.sortKey || uiState.sortKey;
        uiState.sortDir = initial.resume.sortDir === 'desc' ? 'desc' : 'asc';
      }
      uiState.viewMenuOpen = false;
      uiState.viewEditor = null;
      uiState.viewEditorError = '';
      uiState.scrollHintDismissed = false;
    }
    let expandedPosition = '';
    let loadError = '';
    let byeCacheDoc = null;
    let byeCacheMap = {};
    let teamSignature = '';
    let lastLeague = '';
    let snapshotSig = '';
    const savedLeagueFilters = {};
    const searchDelay = Number.isFinite(options.searchDelay) ? Number(options.searchDelay) : 120;
    const ctrlCtx = {
      ctrl,
      doc,
      rootEl,
      rootGlobal: root,
      refs,
      uiState,
      initial,
      injectedStorage,
      followStore,
      viewMod,
      viewEnabled,
      viewStore,
      weeklyMod,
      compareMod,
      boardMod,
      snakeMod,
      recapMod,
      identity,
      baseMod,
      options,
      esc,
      el,
      searchDelay,
      savedLeagueFilters,
      SCOPE_ATLAS,
      SCOPE_BASE,
      SCOPE_BOARD,
      SCOPE_RECAP,
      SCOPE_RANK,
      BOARD_SORT_KEYS,
      BOARD_DEFAULT_SORT,
      DEFAULT_SORT,
      BASE_DEFAULT_SORT,
      DEFAULT_RANGE,
      SNAKE_DEFAULT,
      SNAPSHOT_PAGE,
      COLUMNS,
      BASE_COLUMNS,
      defaultDirForScope,
      normalizeScope,
      leagueDisplayName,
      weeksLabel,
      normalizeDisplayRange,
      normalizeBaseFilter,
      normalizePositionsForScope,
      normalizeRecapLeague,
      normalizeRecapRound,
      normalizeRecapTeam,
      normalizeBidBound,
      normalizePriceSort,
      normalizeText,
      sortableKeysForScope,
      isPanelScope,
      defaultSortForScope,
      idCompare,
      filterCenterRows,
      sortCenterRows,
      getLatestModel: () => latestModel,
      getLatestBase: () => latestBase,
      getLatestRecap: () => latestRecap,
      getLatestSnapshot: () => latestSnapshot,
      getLatestReference: () => latestReference,
      getBaseModel: () => baseModel,
      getByeCacheMap: () => byeCacheMap,
      getExpandedPosition: () => expandedPosition,
      setExpandedPosition: (v) => {
        expandedPosition = v;
      },
      weeklyDocUsable: () => weeklyDocUsable(),
      weeklyOptionsForRow: (r) => weeklyOptionsForRow(r),
      handleWeekClick: (a, h) => handleWeekClick(a, h),
      closeWeekDialog: (r, f) => closeWeekDialog(r, f),
      currentViewNeedsWeekly: () => currentViewNeedsWeekly(),
      currentViewModel: () => currentViewModel(),
      needsDst: () => needsDst(),
      atlasDst: () => atlasDst(),
      singlePosition: () => singlePosition(),
      viewBoardAllowed: () => viewBoardAllowed(),
      viewTableActive: () => viewTableActive(),
      reconcileViewSort: () => reconcileViewSort(),
      saveScrollPosition: () => saveScrollPosition(),
      restoreScrollPosition: (p) => restoreScrollPosition(p),
      referenceDisplayAllowed: (d) => referenceDisplayAllowed(d),
      activeViewSortKeys: () => activeViewSortKeys(),
      viewFieldIdForSortKey: (k) => viewFieldIdForSortKey(k),
      defaultViewSortForScope: (s) => defaultViewSortForScope(s),
      defaultDirForViewKey: (k) => defaultDirForViewKey(k),
      viewProfileForRow: (r) => viewProfileForRow(r),
      buildBoardDynamicView: (rows) => buildBoardDynamicView(rows),
      handleViewClick: (a, h) => handleViewClick(a, h),
      renderViewUi: () => renderViewUi(),
      closeViewEditor: (r) => closeViewEditor(r),
      focusViewTrigger: () => focusViewTrigger(),
      hideViewNameTip: () => hideViewNameTip(),
      isViewNameTipFromFocus: () => isViewNameTipFromFocus(),
      canonicalCompareKeyOf: (r) => canonicalCompareKeyOf(r),
      handleCompareToggleAction: (k, i, o) => handleCompareToggleAction(k, i, o),
      openComparePanel: (h) => openComparePanel(h),
      closeComparePanel: (o) => closeComparePanel(o),
      handleBoardClick: (h, e) => handleBoardClick(h, e),
      persistBoardPrefs: () => persistBoardPrefs(),
      switchShared: (v) => switchShared(v),
      performBoardJump: (j, o) => performBoardJump(j, o),
      applyScopeChange: (next) => applyScopeChange(next),
      renderBoardScope: () => renderBoardScope(),
      renderCompareTray: () => renderCompareTray(),
      renderHighlightNote: (rows) => renderHighlightNote(rows),
      renderPosTabs: (rows, counts) => renderPosTabs(rows, counts),
      renderSources: () => renderSources(),
      syncTeamOptions: (rows) => syncTeamOptions(rows),
      updateClearButtons: (s) => updateClearButtons(s),
      emit: () => emit(),
      restore: (v) => restore(v),
      render: () => render(),
    };
    const weeklyCtrl = weeklyCtrlMod.createWeeklyController(ctrlCtx);
    const viewsCtrl = viewsCtrlMod.createViewsController(ctrlCtx);
    const compareCtrl = compareCtrlMod.createCompareController(ctrlCtx);
    const boardCtrl = boardCtrlMod.createBoardController(ctrlCtx);
    const eventsCtrl = eventsCtrlMod.createEventsController(ctrlCtx);
    const {
      weeklyDocUsable,
      ensureWeeklyLoaded,
      weeklyOptionsForRow,
      renderWeeklyStatus,
      closeWeekDialog,
      handleWeekClick,
    } = weeklyCtrl;
    const {
      viewTableActive,
      referenceDisplayAllowed,
      viewBoardAllowed,
      atlasDst,
      singlePosition,
      currentViewModel,
      currentViewNeedsWeekly,
      needsDst,
      viewFieldIdForSortKey,
      activeViewSortKeys,
      defaultViewSortForScope,
      defaultDirForViewKey,
      reconcileViewSort,
      viewProfileForRow,
      dynamicCellsForRow,
      sortViewMainRows,
      viewHeadMarkup,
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
      closeViewEditor,
      saveScrollPosition,
      restoreScrollPosition,
      buildBoardDynamicView,
      handleViewClick,
      onDragStart,
      onDragOver,
      onDrop,
      onDragEnd,
      isViewNameTipFromFocus,
    } = viewsCtrl;
    const {
      captureBodyFocus,
      restoreBodyFocus,
      applyScopeChange,
      onClick,
      onInput,
      onChange,
      onScroll,
      onKeydown,
      onDocClick,
    } = eventsCtrl;

    function emit() {
      if (typeof options.onStateChange === 'function') {
        const params = centerParamsFor(uiState);
        if (viewEnabled && uiState.scope === SCOPE_ATLAS) {
          params.centerBase = uiState.baseFilter === 'all' ? '' : uiState.baseFilter;
          params.mode = uiState.sharedDraft ? 'draft' : 'season';
          if (uiState.snakeDraftFromUrl || ctrl.boardPrefsHydratedFor) {
            params.centerBoardN = String(uiState.snakeDraft.teams);
            params.centerBoardS = String(uiState.snakeDraft.slot);
            params.centerBoardRounds = String(uiState.snakeDraft.rounds);
          }
        }
        options.onStateChange(params);
      }
    }

    function syncTeamOptions(rows) {
      const select = refs.team;
      if (!select) return;
      const teams = [...new Set(rows.map((row) => row.team).filter(Boolean))].sort();
      const sig = teams.join('|');
      if (sig !== teamSignature) {
        teamSignature = sig;
        select.innerHTML =
          '<option value="ALL">全部球队</option>' +
          teams.map((team) => `<option value="${esc(team)}">${esc(team)}</option>`).join('');
      }
      if (uiState.team !== 'ALL' && !teams.includes(uiState.team)) uiState.team = 'ALL';
      if (select.value !== uiState.team) select.value = uiState.team;
    }

    function renderScopeTabs() {
      const host = refs.scopeTabs;
      if (!host) return;
      const draftMode = uiState.sharedDraft || isPanelScope(uiState.scope);
      const mode = draftMode ? 'draft' : 'season';
      const modeTabs = [
        { value: 'season', label: '赛季模式', hint: '图鉴球员与基础名单：按当前联盟赛季得分排名' },
        {
          value: 'draft',
          label: '选秀模式',
          hint: '2026 选秀历史参考榜、2026 选秀复盘与 2027 正式快照',
        },
      ]
        .map((tab) => {
          const active = mode === tab.value ? 'true' : 'false';
          return `<button type="button" class="atlas-sub-pill center-mode-tab" data-center-action="mode" data-center-mode="${tab.value}" aria-pressed="${active}" title="${esc(tab.hint)}">${esc(tab.label)}</button>`;
        })
        .join('');
      const views =
        mode === 'draft'
          ? [
              {
                value: SCOPE_BOARD,
                label: '选秀排名',
                hint: '2026 选秀历史参考榜（历史存档）与个人蛇形签位定位',
              },
              {
                value: SCOPE_RECAP,
                label: '选秀复盘',
                hint: '2026 两盟真实选秀记录：精英盟按实际顺位，工资帽盟按实际成交',
              },
              {
                value: SCOPE_RANK,
                label: '2027 正式快照',
                hint: '2027 选秀快照排名：默认前 400，搜索覆盖全库；未录入时显示空态',
              },
            ]
          : [
              { value: SCOPE_ATLAS, label: '图鉴球员', hint: '按当前联盟赛季得分排名的图鉴名录' },
              {
                value: SCOPE_BASE,
                label: '基础名单',
                hint: '已核实身份、资料状态与图鉴排名（仅在图鉴内有效，只读）',
              },
            ];
      if (draftMode && viewEnabled) {
        views[0].label = '历史参考榜';
        views.unshift({ value: SCOPE_ATLAS, label: '图鉴球员', hint: '在同一名单查看选秀顺序' });
      }
      const viewTabs = views
        .filter((tab) => !viewEnabled || ![SCOPE_ATLAS, SCOPE_BASE].includes(tab.value))
        .map((tab) => {
          const active = uiState.scope === tab.value ? 'true' : 'false';
          return `<button type="button" class="atlas-pos-tab center-scope-tab" data-center-action="scope" data-center-scope="${tab.value}" aria-pressed="${active}" title="${esc(tab.hint)}">${esc(tab.label)}</button>`;
        })
        .join('');
      host.innerHTML =
        `<div class="center-mode-tabs" role="group" aria-label="数据中心模式">${modeTabs}</div>` +
        `<div class="center-view-tabs" role="group" aria-label="${draftMode ? '选秀模式年份视图' : '赛季模式视图'}">${viewTabs}</div>`;
    }

    function renderBaseFilters() {
      const host = refs.baseFilters;
      if (!host) return;
      if (viewEnabled && uiState.scope === SCOPE_ATLAS && !baseModel) {
        host.hidden = false;
        const failed = latestBase.status === 'error';
        const choice = el('center-material-choice');
        if (choice) choice.textContent = failed ? ' · 加载失败，展开重试' : '';
        host.innerHTML = failed
          ? '<span role="status">基础资料暂不可用，仍可浏览图鉴球员。</span><button type="button" class="button ghost center-retry" data-center-action="retry-base">重试基础资料</button>'
          : '<span role="status">正在加载资料分类…</span>';
        return;
      }
      if (
        !baseModel ||
        (uiState.scope !== SCOPE_BASE && !(viewEnabled && uiState.scope === SCOPE_ATLAS))
      ) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      host.hidden = false;
      const counts = baseModel?.meta?.counts || {};
      const defs = baseMod ? baseMod.BASE_FILTERS : [{ value: 'all', label: '全部' }];
      const countFor = (value) => {
        if (value === 'all') return counts.all ?? 0;
        if (value === 'atlas') return counts.atlas ?? 0;
        if (value === 'base') return counts.baseOnly ?? 0;
        return counts.dst ?? 0;
      };
      const choice = el('center-material-choice');
      if (choice)
        choice.textContent =
          uiState.baseFilter === 'all'
            ? ''
            : ' · ' + (defs.find((x) => x.value === uiState.baseFilter)?.label || '');
      host.innerHTML = defs
        .map((def) => {
          const active = uiState.baseFilter === def.value ? 'true' : 'false';
          return `<button type="button" class="atlas-sub-pill center-base-filter" data-center-action="base-filter" data-center-base-filter="${esc(def.value)}" aria-pressed="${active}">${esc(def.label)} <span>${countFor(def.value)}</span></button>`;
        })
        .join('');
    }

    function renderPosTabs(rows, posCounts) {
      const host = refs.posTabs;
      if (!host) return;
      const order = uiState.scope === SCOPE_ATLAS && !viewEnabled ? POS_ORDER : BASE_POS_ORDER;
      const index = latestModel?.index;
      const allActive = uiState.positions.length === 0 ? 'true' : 'false';
      const buttons = [
        `<button type="button" class="atlas-pos-tab center-pos-tab" data-center-action="pos" data-center-pos="ALL" aria-pressed="${allActive}">全部 <span>${rows.length}</span></button>`,
      ];
      for (const pos of order) {
        const active = uiState.positions.includes(pos) ? 'true' : 'false';
        const label =
          pos === 'D/ST' || pos === 'DST'
            ? '团队防守'
            : String(index?.positions?.[pos]?.label || '');
        const count =
          pos === 'D/ST' && uiState.scope === SCOPE_ATLAS && latestModel?.season === 2026
            ? 32
            : posCounts[pos] || 0;
        buttons.push(
          `<button type="button" class="atlas-pos-tab center-pos-tab" data-center-action="pos" data-center-pos="${esc(pos)}" aria-pressed="${active}">${esc(pos)}${label ? ` <small>${esc(label)}</small>` : ''} <span>${count}</span></button>`
        );
      }
      host.innerHTML = buttons.join('');
    }

    function renderSubPosPills(model) {
      const host = refs.subPos;
      if (!host) return;
      const applicable =
        uiState.scope === SCOPE_ATLAS && subPosApplicable(model.league, uiState.positions);
      host.hidden = !applicable;
      if (!applicable) {
        host.innerHTML = '';
        return;
      }
      host.innerHTML =
        '<span class="atlas-sub-label">工资帽细分：</span>' +
        ['ALL', ...SUBPOS_ORDER]
          .map((sp) => {
            const active = uiState.subPos === sp ? 'true' : 'false';
            return `<button type="button" class="atlas-sub-pill" data-center-action="subpos" data-center-subpos="${sp}" aria-pressed="${active}">${sp === 'ALL' ? '细分不限' : sp}</button>`;
          })
          .join('');
    }

    function applyHeadForScope() {
      const row = refs.headRow;
      if (refs.tableWrap && typeof refs.tableWrap.setAttribute === 'function') {
        refs.tableWrap.setAttribute('data-view-active', viewTableActive() ? '1' : '0');
        refs.tableWrap.setAttribute(
          'data-view-kind',
          viewTableActive() ? currentViewModel().id : ''
        );
      }
      if (!row) return;
      if (viewTableActive()) {
        row.innerHTML = viewHeadMarkup(uiState.scope);
        baseHeadApplied = false;
        return;
      }
      if (uiState.scope === SCOPE_BASE) {
        if (!baseHeadApplied) {
          row.innerHTML = baseHeadMarkup();
          baseHeadApplied = true;
        }
      } else if (baseHeadApplied) {
        row.innerHTML = atlasHeadMarkup;
        baseHeadApplied = false;
      }
    }

    function renderSortState() {
      if (viewTableActive()) {
        const keys = [
          'rank',
          'name',
          'pos',
          ...currentViewModel().cols.map((fid) => viewMod.FIELD_MAP[fid].sortKey),
        ];
        for (const key of new Set(keys)) {
          const th = el(`center-th-${key}`);
          const arrow = el(`center-arrow-${key}`);
          const active = uiState.sortKey === key;
          if (th && typeof th.setAttribute === 'function') {
            th.setAttribute(
              'aria-sort',
              active ? (uiState.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'
            );
          }
          if (arrow) arrow.textContent = active ? (uiState.sortDir === 'desc' ? '↓' : '↑') : '↕';
        }
        return;
      }
      for (const col of columnsForScope(uiState.scope)) {
        if (col.sortable === false) continue;
        const th = uiState.scope === SCOPE_BASE ? el(`center-th-${col.key}`) : refs.th[col.key];
        const arrow =
          uiState.scope === SCOPE_BASE ? el(`center-arrow-${col.key}`) : refs.arrow[col.key];
        const active = uiState.sortKey === col.key;
        if (th) {
          th.setAttribute(
            'aria-sort',
            active ? (uiState.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'
          );
        }
        if (arrow) arrow.textContent = active ? (uiState.sortDir === 'desc' ? '↓' : '↑') : '↕';
      }
    }

    function renderSources() {
      const host = refs.sources;
      if (!host) return;
      if (uiState.scope === SCOPE_BASE) {
        host.innerHTML = renderBaseSourcesMarkup(baseModel);
        return;
      }
      if (uiState.scope === SCOPE_BOARD) {
        host.innerHTML =
          boardMod && typeof boardMod.renderReferenceDetails === 'function'
            ? boardMod.renderReferenceDetails(
                latestReference.status === 'ready' ? latestReference.doc : null
              )
            : '<p class="center-source-note" data-source="status">2026 选秀历史参考榜数据尚未载入。</p>';
        return;
      }
      host.innerHTML =
        renderAtlasSourcesMarkup(latestModel) +
        (viewEnabled && uiState.scope === SCOPE_ATLAS && baseModel
          ? renderBaseSourcesMarkup(baseModel)
          : '');
    }

    function renderHighlightNote(rows) {
      const host = refs.highlightNote;
      if (!host) return;
      const hi = uiState.highlight || {};
      if (hi.unknownId) {
        host.hidden = false;
        host.textContent = `链接中的球员 ID「${String(hi.unknownId)}」不在当前名录，未自动选中任何球员。`;
        return;
      }
      const row = hi.id ? rows.find((item) => item.id === hi.id) : null;
      if (!row) {
        host.hidden = true;
        host.textContent = '';
        return;
      }
      host.hidden = false;
      if (uiState.scope === SCOPE_BASE) {
        const tail =
          row.status === 'atlas'
            ? '点击姓名进入原图鉴；列表不会自动打开详情。'
            : '该条目仅有基础资料或为团队实体，不提供图鉴详情链接，也不会自动打开详情。';
        host.textContent = `已高亮链接指定的基础名单条目：${row.name}（${row.pos || '—'} · ${row.teamLabel || row.team || 'FA'}）。${tail}`;
        return;
      }
      host.textContent = `已高亮链接指定的球员：${row.name}（${row.pos || '—'} · ${row.team || 'FA'}）。点击姓名进入原图鉴；列表不会自动打开详情。`;
    }

    function renderErrorBlock(model) {
      const host = refs.error;
      if (!host) return;
      if (uiState.scope === SCOPE_BASE) {
        if (latestBase.status === 'error') {
          const message = baseMod
            ? baseMod.errorMessage(latestBase.error)
            : '基础名单读取失败，原图鉴仍可正常使用。';
          host.hidden = false;
          host.innerHTML = `<span>${esc(message)}</span><button type="button" class="button ghost center-retry" data-center-action="retry-base">重试基础名单</button>`;
          return;
        }
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const state = model.rulesState;
      if (state !== 'error' && state !== 'unavailable') {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const message =
        state === 'unavailable'
          ? '当前联盟计分规则暂不可用：列表仍可浏览球员身份与位置，得分与名次暂不显示。'
          : '当前联盟得分暂不可用：列表仍可浏览球员身份与位置，可点击重试重新加载规则。';
      host.hidden = false;
      host.innerHTML = `<span>${esc(message)}</span><button type="button" class="button ghost center-retry" data-center-action="retry">重试</button>`;
    }

    function baseStatusText() {
      const meta = baseModel?.meta || {};
      const parts = [`基础名单已加载：${baseModel.rows.length} 条`];
      if (meta.dataVersion) parts.push(`数据版本 ${meta.dataVersion}`);
      if (meta.weekLabel) parts.push(`覆盖 ${meta.weekLabel}`);
      parts.push('只读脱敏身份与资料状态');
      return parts.join(' · ');
    }

    function baseSummaryText(model, matchedRows) {
      const meta = baseModel?.meta || {};
      const counts = meta.counts || {};
      const season = meta.season ?? model.season ?? '—';
      let text = `${leagueDisplayName(model)} · ${season} 常规赛 · 基础名单 ${baseModel.rows.length} 条（图鉴 ${counts.atlas ?? '—'} · 仅基础资料 ${counts.baseOnly ?? '—'} · D/ST ${counts.dst ?? '—'}）· 命中 ${matchedRows.length} 条`;
      if (meta.weekLabel) text += ` · 覆盖 ${meta.weekLabel}`;
      if (meta.dataVersion) text += ` · 数据版本 ${meta.dataVersion}`;
      if (baseModel.anomalies.length)
        text += ` · 异常 ${baseModel.anomalies.length} 条（重复键未列入）`;
      return text;
    }

    function renderRows(model, sortedRows, matchedRows, scope) {
      const body = refs.body;
      if (!body) return;
      const base = scope === SCOPE_BASE;
      const useView = viewTableActive();
      const colspan = useView ? 3 + currentViewModel().cols.length : base ? 6 : 8;
      const keepFocus = captureBodyFocus();
      if (!matchedRows.length) {
        const notListed = '当前核心名单未收录：';
        const missNote = '未收录不代表 ESPN 无此球员，也不代表未被选中。';
        const emptyText = base
          ? model.rows.length
            ? uiState.query
              ? `${notListed}没有符合条件的基础名单条目。可调整筛选，或点击「清空条件」恢复完整基础名单。${missNote}`
              : '没有符合条件的基础名单条目。可调整筛选，或点击「清空条件」恢复完整基础名单。'
            : '基础名单为空：当前只读数据源没有可展示条目。'
          : model.rows.length
            ? uiState.query
              ? `${notListed}没有找到符合条件的球员。可调整筛选，或点击「清空条件」恢复完整名录。${missNote}`
              : '没有找到符合条件的球员。可调整筛选，或点击「清空条件」恢复完整名录。'
            : '名录为空：当前索引暂无球员记录。';
        body.innerHTML = `<tr><td colspan="${colspan}" class="empty-state center-empty">${esc(emptyText)}</td></tr>`;
        restoreBodyFocus(keepFocus);
        return;
      }
      const highlightId = uiState.highlight?.id || '';
      body.innerHTML = sortedRows
        .map((row, i) => {
          const line = pickLine(i, colspan);
          const cmpSource = base ? row : { ...row, playerKey: row.id };
          const opts = {
            league: model.league,
            highlighted: row.id === highlightId,
            identityIndex: model.identityIndex,
            compareOpen: uiState.compareOpen,
            compareKey: canonicalCompareKeyOf(cmpSource),
            compared: isComparedCanonical(cmpSource),
            viewMode: useView,
            showTotal:
              useView && ['trend', 'season', 'stability', 'boom'].includes(currentViewModel().id),
          };
          if (useView) opts.dynamicCellsHtml = dynamicCellsForRow(row);
          if (row.dstTeam)
            return (
              line +
              `<tr class="center-row dst-team" data-center-row-id="${esc(row.id)}"><td class="c-rank">${row.rank ?? '—'}</td><td class="c-name"><div class="center-player-cell">${dstBadge(row.team)}<span class="dst-name" title="${esc(row.name)}">${dstNameMarkup(row.name)}</span></div></td><td class="c-pos"><span class="atlas-pos-badge">D/ST</span></td>${opts.dynamicCellsHtml}</tr>`
            );
          return (
            line +
            (base || row.extra
              ? renderBaseRowMarkup(row, { ...opts, sharedDraft: uiState.sharedDraft })
              : renderRowMarkup(row, opts))
          );
        })
        .join('');
      restoreBodyFocus(keepFocus);
    }

    function updateClearButtons(scope) {
      if (refs.clearSearch) refs.clearSearch.disabled = !uiState.query;
      if (refs.clearAll) {
        refs.clearAll.disabled = !(
          uiState.query ||
          uiState.positions.length ||
          uiState.team !== 'ALL' ||
          uiState.subPos !== 'ALL' ||
          uiState.eligibility.length ||
          uiState.range !== DEFAULT_RANGE ||
          uiState.priceSort ||
          uiState.baseFilter !== 'all' ||
          (scope === SCOPE_BOARD &&
            (uiState.boardRange !== 400 ||
              uiState.boardRefRound !== 'ALL' ||
              uiState.boardByeWeek !== null ||
              uiState.boardFollowOnly))
        );
      }
    }

    function baseLookup() {
      const map = {};
      if (!baseModel) return map;
      for (const row of baseModel.rows) {
        if (row.espnId) map[row.espnId] = { name: row.name, position: row.pos };
      }
      return map;
    }

    function renderBaseDetail() {
      const host = refs.baseDetail;
      if (!host) return;
      if (!uiState.selectedBaseKey || !baseModel || isPanelScope(uiState.scope)) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const row = baseModel.rows.find((item) => item.playerKey === uiState.selectedBaseKey);
      if (!row) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      host.hidden = false;
      host.innerHTML = recapMod
        ? recapMod.renderBaseDetail({
            row,
            league: latestModel?.league || '',
            followList: followStore ? followStore.follows() : [],
            compareList: followStore ? followStore.compares() : [],
            meta: followStore ? followStore.meta() : {},
            lookup: centerLookup(),
            notice: uiState.compareNotice || uiState.followNotice,
          })
        : '';
    }

    function centerLookup() {
      const map = baseLookup();
      if (boardCompareAllowed()) {
        for (const row of ctrl.latestBoardEnriched) {
          map[row.playerKey] = {
            name: row.name,
            position: row.positionLabel,
            team: row.currentTeam || row.archiveTeam,
            summary: `2026 选秀历史参考榜 K=${row.displayRank} · 存档队码 ${row.archiveTeam} · 现队码 ${row.currentTeam}`,
          };
        }
      }
      const put = (key, info) => {
        if (key && !map[key]) map[key] = info;
      };
      if (latestModel && Array.isArray(latestModel.rows)) {
        for (const row of latestModel.rows) {
          const rankText = row.rank == null ? '—' : String(row.rank);
          const info = {
            name: row.name,
            position: row.pos,
            team: row.team,
            summary: `图鉴球员 · 赛季排名 ${rankText} · 球队 ${row.team || '—'}`,
          };
          put(row.id, info);
          put(canonicalCompareKeyOf(row), info);
        }
      }
      if (baseModel && Array.isArray(baseModel.rows)) {
        for (const row of baseModel.rows) {
          const info = {
            name: row.name,
            position: row.pos,
            team: row.teamLabel || row.team,
            summary: `${row.statusLabel || '基础名单'} · 球队 ${row.teamLabel || row.team || 'FA'}`,
          };
          put(row.playerKey, info);
          put(canonicalCompareKeyOf(row), info);
        }
      }
      const snapshotDoc =
        latestSnapshot && latestSnapshot.status === 'ready' ? latestSnapshot.doc : null;
      if (snapshotDoc && snapshotDoc.state === 'ok' && Array.isArray(snapshotDoc.rows)) {
        for (const row of snapshotDoc.rows) {
          const id = String(row.sourcePlayerId ?? '').trim();
          if (!id) continue;
          const position =
            row.position ||
            (Array.isArray(row.eligiblePositions) && row.eligiblePositions[0]) ||
            '—';
          const rank = row.displayRank == null ? '未排名' : `排名 ${row.displayRank}`;
          put(`espn:${id}`, {
            name: row.name || row.playerName || `ESPN 球员 ${id}`,
            position,
            team: row.teamAtCaptured || '—',
            summary: `2027 选秀快照 · ${rank} · 当时球队 ${row.teamAtCaptured || '—'}`,
          });
        }
      }
      const recapDoc = latestRecap && latestRecap.status === 'ready' ? latestRecap.doc : null;
      if (recapDoc && recapDoc.leagues && typeof recapDoc.leagues === 'object') {
        for (const slug of Object.keys(recapDoc.leagues)) {
          const league = recapDoc.leagues[slug];
          const events = league && Array.isArray(league.events) ? league.events : [];
          const auction = String(league && league.draftType).toUpperCase() === 'AUCTION';
          for (const event of events) {
            const id = String(event.espnPlayerId ?? '').trim();
            const key = id ? `espn:${id}` : `event:${String(event.sourceEventId ?? '').trim()}`;
            const detail = auction
              ? `2026 选秀复盘 · 成交 ${recapMod && recapMod.moneyText ? recapMod.moneyText(event.bidAmount) : String(event.bidAmount ?? '—')} · ${event.teamName || event.teamAbbrev || '—'}`
              : `2026 选秀复盘 · 总顺位 #${event.overallPickNumber ?? '—'} · ${event.teamName || event.teamAbbrev || '—'}`;
            put(key, {
              name: event.playerName,
              position: event.position,
              team: event.teamName || event.teamAbbrev,
              summary: detail,
            });
          }
        }
      }
      return map;
    }

    const {
      boardCompareAllowed,
      canonicalCompareKeyOf,
      isComparedCanonical,
      reconcileCompareStore,
      openComparePanel,
      closeComparePanel,
      handleCompareToggleAction,
      renderCompareTray,
    } = compareCtrl;
    function renderPanelScope(scope) {
      if (refs.tableWrap) refs.tableWrap.hidden = true;
      if (scope === SCOPE_BOARD) {
        renderBoardScope();
        return;
      }
      if (refs.draftSetup) {
        refs.draftSetup.hidden = true;
        refs.draftSetup.innerHTML = '';
      }
      if (refs.baseFilters) {
        refs.baseFilters.hidden = true;
        refs.baseFilters.innerHTML = '';
      }
      if (refs.posTabs) refs.posTabs.innerHTML = '';
      if (refs.subPos) {
        refs.subPos.hidden = true;
        refs.subPos.innerHTML = '';
      }
      if (refs.error) {
        refs.error.hidden = true;
        refs.error.innerHTML = '';
      }
      if (refs.baseDetail) {
        refs.baseDetail.hidden = true;
        refs.baseDetail.innerHTML = '';
      }
      if (refs.status) {
        refs.status.textContent =
          scope === SCOPE_RECAP
            ? '2026 选秀复盘：仅展示两盟实际选秀记录（不展示模拟顺位设置与预测红线）'
            : '2027 选秀排名快照：内部只读数据；未录入时仅显示空态，不回退到 2026 或赛季得分';
      }
      if (!recapMod) {
        if (refs.summary) refs.summary.textContent = '选秀组件未能加载';
        if (refs.recapPanel) {
          refs.recapPanel.hidden = false;
          refs.recapPanel.innerHTML =
            '<p class="center-recap-empty" data-recap-state="unavailable">选秀组件未能加载，请刷新重试。</p>';
        }
        return;
      }
      if (refs.recapPanel) {
        const lookup = centerLookup();
        const follows = followStore ? followStore.follows() : [];
        const compares = followStore ? followStore.compares() : [];
        const meta = followStore ? followStore.meta() : {};
        if (scope === SCOPE_RANK) {
          const sig = [
            uiState.league,
            uiState.range,
            uiState.query,
            uiState.positions.join(','),
            uiState.team,
            uiState.sortKey,
            uiState.sortDir,
            JSON.stringify(uiState.snake),
            latestSnapshot.doc?.dataVersion || latestSnapshot.status,
          ].join('|');
          if (sig !== snapshotSig) {
            snapshotSig = sig;
            uiState.snapshotLimit = SNAPSHOT_PAGE;
          }
        }
        refs.recapPanel.hidden = false;
        refs.recapPanel.innerHTML =
          scope === SCOPE_RECAP
            ? recapMod.renderRecapPanel({
                status: latestRecap.status,
                doc: latestRecap.doc,
                error: latestRecap.error,
                league: uiState.league,
                query: uiState.query,
                priceSort: uiState.priceSort,
                round: uiState.round,
                positions: uiState.positions,
                team: uiState.recapTeam,
                highlightTeam: uiState.recapHighlight,
                bidMin: uiState.bidMin,
                bidMax: uiState.bidMax,
                compareOpen: uiState.compareOpen,
                followList: follows,
                compareList: compares,
                meta,
                lookup,
                detailKey: uiState.recapDetailKey,
              })
            : recapMod.renderSnapshotPanel({
                status: latestSnapshot.status,
                doc: latestSnapshot.doc,
                error: latestSnapshot.error,
                range: uiState.range,
                query: uiState.query,
                positions: uiState.positions,
                team: uiState.team,
                sortKey: uiState.sortKey,
                sortDir: uiState.sortDir,
                snake: uiState.snake,
                limit: uiState.snapshotLimit,
                compareOpen: uiState.compareOpen,
                followList: follows,
                compareList: compares,
                meta,
                lookup,
              });
      }
      if (refs.summary) {
        if (scope === SCOPE_RECAP) {
          refs.summary.textContent = uiState.query
            ? `选秀复盘核心名单搜索：${uiState.query}（实际选中与未选中分列，未选中不写入成交记录）`
            : '2026 选秀复盘 · 仅实际选秀记录 · 精英盟按总顺位 / 工资帽盟按成交顺序与成交价';
        } else {
          refs.summary.textContent = uiState.query
            ? `2027 快照核心名单搜索：${uiState.query}（仅核心名单内球员，范围外 / 未排名已标注）`
            : '2027 选秀排名快照 · 默认前 400 · 可切换范围或搜索核心名单';
        }
        // 核心名单降级 / 跨赛季提示：仅在有提示时追加，不改变既有默认文案
        const coreDoc = scope === SCOPE_RECAP ? latestRecap.doc : latestSnapshot.doc;
        const coreNotice =
          rangeMod && typeof rangeMod.coreNoticeText === 'function'
            ? rangeMod.coreNoticeText(coreDoc)
            : '';
        if (coreNotice) refs.summary.textContent = `${refs.summary.textContent}｜${coreNotice}`;
      }
      renderHighlightNote([]);
      updateClearButtons(scope);
      renderCompareTray();
    }

    const {
      persistBoardPrefs,
      switchShared,
      draftRows,
      draftTools,
      pickLine,
      renderBoardScope,
      performBoardJump,
      handleBoardClick,
    } = boardCtrl;
    function render() {
      const model = latestModel;
      refs.status?.setAttribute?.(
        'data-quiet',
        uiState.scope === SCOPE_ATLAS && model?.rulesState === 'ready' ? '1' : '0'
      );
      if (!model) {
        renderViewUi();
        return;
      }
      reconcileCompareStore();
      renderViewUi();
      ensureWeeklyLoaded();
      renderWeeklyStatus();
      const scope = uiState.scope;
      if (uiState.subPos !== 'ALL' && !subPosApplicable(model.league, uiState.positions)) {
        uiState.subPos = 'ALL';
      }
      const material = el('center-material');
      if (material) material.hidden = isPanelScope(scope);
      if (isPanelScope(scope)) {
        if (refs.tableWrap && typeof refs.tableWrap.setAttribute === 'function') {
          refs.tableWrap.setAttribute('data-view-active', '0');
        }
        renderScopeTabs();
        if (rootEl.classList) {
          if (typeof rootEl.classList.remove === 'function')
            rootEl.classList.remove('is-base-scope');
        }
        if (refs.search && refs.search.value !== uiState.query) refs.search.value = uiState.query;
        renderPanelScope(scope);
        updateViewScrollIndicators();
        return;
      }
      if (refs.tableWrap) refs.tableWrap.hidden = false;
      if (refs.draftSetup) {
        refs.draftSetup.hidden = true;
        refs.draftSetup.innerHTML = '';
      }
      if (refs.recapPanel) {
        refs.recapPanel.hidden = true;
        refs.recapPanel.innerHTML = '';
      }
      let activeModel = model;
      let scopeRows = [];
      let matched = [];
      const posCounts = {};
      const baseReady = scope === SCOPE_BASE && latestBase.status === 'ready' && Boolean(baseModel);
      if (scope === SCOPE_BASE) {
        if (baseReady) {
          scopeRows = baseModel.rows;
          activeModel = {
            ...model,
            rows: scopeRows,
            season: baseModel.meta.season ?? model.season,
          };
        } else {
          activeModel = { ...model, rows: [] };
        }
      } else {
        scopeRows = model.rows;
      }
      if (scope === SCOPE_ATLAS && viewEnabled && baseModel) {
        const keys = new Set(
          scopeRows.flatMap((r) => [r.id, r.espnId].filter(Boolean).map(String))
        );
        const extras = baseModel.rows
          .filter(
            (r) =>
              r.status !== 'atlas' &&
              ![r.playerKey, r.espnId, r.atlasId].some((k) => k && keys.has(String(k)))
          )
          .map((r) => ({ ...r, id: r.playerKey, extra: true, valid: false, rank: null }));
        scopeRows = scopeRows.concat(extras);
        activeModel = { ...model, rows: scopeRows };
      }
      if (scope === SCOPE_ATLAS || baseReady) syncTeamOptions(scopeRows);
      if (scope === SCOPE_BASE) {
        if (baseReady) {
          matched = baseMod.filterBaseRows(scopeRows, {
            positions: uiState.positions,
            team: uiState.team,
            query: uiState.query,
            baseFilter: uiState.baseFilter,
          });
          for (const row of scopeRows) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
        }
      } else {
        if (atlasDst()) {
          const records = weeklyDocUsable() ? Object.values(ctrl.latestWeekly.doc.dst || {}) : [];
          scopeRows = records.length
            ? records
                .map((r) => {
                  const total = Number(r.validPoints.reduce((a, b) => a + b, 0).toFixed(2));
                  return {
                    id: r.key,
                    playerKey: r.key,
                    espnId: r.espnId,
                    dstTeam: true,
                    name: r.name,
                    team: r.team,
                    pos: 'D/ST',
                    status: 'team_entity',
                    entityType: 'team_entity',
                    valid: true,
                    total,
                    games: r.validPoints.length,
                    ppg: total / r.validPoints.length,
                    bye: r.entries.find((e) => e.status === 'bye')?.week,
                  };
                })
                .sort(rankComparator)
            : scopeRows.filter((r) => r.status === 'team_entity');
          if (records.length)
            applyCompetitionRanks(scopeRows, (r, rank) => {
              r.rank = rank;
              r.posRank = rank;
            });
        }
        if (viewEnabled && baseModel && !atlasDst()) {
          if (uiState.baseFilter === 'atlas') scopeRows = scopeRows.filter((r) => !r.extra);
          if (uiState.baseFilter === 'base')
            scopeRows = scopeRows.filter((r) => r.status === 'base_only');
        }
        matched = filterCenterRows(scopeRows, uiState, {
          league: model.league,
          eligibilityScope: model.eligibilityScope,
        });
        for (const row of activeModel.rows) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
      }
      ctrl.sharedMarkers = null;
      if (uiState.sharedDraft) {
        const first = !ctrl.boardPrefsHydratedFor;
        matched = draftRows(matched);
        if (first) emit();
      }
      const sorted = viewTableActive()
        ? sortViewMainRows(matched)
        : sortCenterRows(matched, { key: uiState.sortKey, dir: uiState.sortDir });

      renderScopeTabs();
      if (rootEl.classList) {
        if (uiState.scope === SCOPE_BASE) rootEl.classList.add('is-base-scope');
        else if (typeof rootEl.classList.remove === 'function')
          rootEl.classList.remove('is-base-scope');
      }
      if (refs.search && refs.search.value !== uiState.query) refs.search.value = uiState.query;
      applyHeadForScope();
      renderSortState();
      renderSubPosPills(model);
      renderErrorBlock(model);
      renderSources();

      if (scope === SCOPE_BASE && !baseReady) {
        const pendingText =
          latestBase.status === 'error'
            ? baseMod
              ? baseMod.errorMessage(latestBase.error)
              : '基础名单读取失败，原图鉴仍可正常使用。'
            : latestBase.status === 'loading'
              ? '正在读取基础名单（只读脱敏数据）…'
              : '基础名单尚未加载。';
        if (refs.status) {
          refs.status.textContent =
            latestBase.status === 'error'
              ? '基础名单暂未接入或读取失败'
              : latestBase.status === 'loading'
                ? '正在读取基础名单（只读脱敏数据）…'
                : '基础名单尚未加载';
        }
        if (refs.summary) refs.summary.textContent = '基础名单尚未就绪，可重试或切回图鉴球员';
        renderBaseFilters();
        if (refs.posTabs) refs.posTabs.innerHTML = '';
        renderHighlightNote([]);
        if (refs.baseDetail) {
          refs.baseDetail.hidden = true;
          refs.baseDetail.innerHTML = '';
        }
        if (refs.body) {
          const pendingSpan = viewTableActive() ? 3 + currentViewModel().cols.length : 6;
          refs.body.innerHTML = `<tr><td colspan="${pendingSpan}" class="empty-state center-empty">${esc(pendingText)}</td></tr>`;
        }
        updateClearButtons(scope);
        renderCompareTray();
        return;
      }

      if (scope === SCOPE_BASE) {
        if (refs.status) refs.status.textContent = baseStatusText();
        if (refs.summary) refs.summary.textContent = baseSummaryText(model, matched);
      } else {
        if (refs.status) {
          refs.status.textContent = rulesStatusText(model);
        }
        if (refs.summary)
          refs.summary.textContent = atlasDst()
            ? `D/ST · 团队独立排名 · ${matched.length} 支球队 · W1–W14 静态快照（不随周报更新）`
            : summaryText(model, matched);
      }
      renderBaseFilters();
      renderPosTabs(activeModel.rows, posCounts);
      renderHighlightNote(activeModel.rows);
      if (uiState.sharedDraft) draftTools(sorted);
      renderRows(activeModel, sorted, matched, scope);
      renderBaseDetail();
      updateClearButtons(scope);
      renderCompareTray();
      updateViewScrollIndicators();
    }

    function renderLoadError() {
      refs.status?.setAttribute?.('data-quiet', '0');
      if (refs.status) refs.status.textContent = '无法读取图鉴索引';
      if (refs.summary) refs.summary.textContent = '名录尚未载入';
      if (refs.highlightNote) {
        refs.highlightNote.hidden = true;
        refs.highlightNote.textContent = '';
      }
      if (refs.posTabs) refs.posTabs.innerHTML = '';
      if (refs.subPos) {
        refs.subPos.hidden = true;
        refs.subPos.innerHTML = '';
      }
      if (refs.body) {
        refs.body.innerHTML =
          '<tr><td colspan="8" class="empty-state center-empty">无法读取图鉴索引，请重试。</td></tr>';
      }
      if (refs.error) {
        refs.error.hidden = false;
        refs.error.innerHTML = `<span>${esc(loadError)}</span><button type="button" class="button ghost center-retry" data-center-action="retry">重试</button>`;
      }
      if (refs.clearSearch) refs.clearSearch.disabled = !uiState.query;
      if (refs.clearAll) refs.clearAll.disabled = true;
    }

    rootEl.addEventListener(
      'error',
      (event) => {
        const img = event.target;
        if (!img?.matches?.('.dst-emblem img')) return;
        if (img.src.endsWith('/wsh.png')) img.src = img.src.replace('/wsh.png', '/was.png');
        else img.remove();
      },
      true
    );
    rootEl.addEventListener('click', onClick);
    rootEl.addEventListener('input', onInput);
    rootEl.addEventListener('change', onChange);
    rootEl.addEventListener('keydown', onKeydown);
    if (viewEnabled) {
      rootEl.addEventListener('dragstart', onDragStart);
      rootEl.addEventListener('dragover', onDragOver);
      rootEl.addEventListener('drop', onDrop);
      rootEl.addEventListener('dragend', onDragEnd);
      rootEl.addEventListener('pointerdown', onViewNamePointerDown);
      rootEl.addEventListener('pointerup', cancelViewNamePress);
      rootEl.addEventListener('pointercancel', cancelViewNamePress);
      rootEl.addEventListener('pointermove', cancelViewNamePress);
      rootEl.addEventListener('focusin', onViewNameFocusIn);
      rootEl.addEventListener('focusout', onViewNameFocusOut);
      rootEl.addEventListener('click', onViewNameLongPressClick, true);
    }
    if (typeof doc.addEventListener === 'function') {
      doc.addEventListener('keydown', onKeydown);
      if (viewEnabled) doc.addEventListener('pointerdown', onDocClick);
    }
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('scroll', onScroll, { passive: true });
      if (viewEnabled) root.addEventListener('resize', onTableViewportResize, { passive: true });
    }

    function update(input = {}) {
      const index = input.index || null;
      const league = String(input.league || index?.defaultLeague || '');
      const leagueChanged = Boolean(lastLeague && league !== lastLeague);
      if (leagueChanged) {
        uiState.eligibility = [];
        uiState.subPos = 'ALL';
        // 切盟丢弃旧响应：递增 token，旧周分请求即使后到也不会写入新联盟状态
        ctrl.weeklyToken += 1;
        ctrl.latestWeekly = {
          status: 'idle',
          doc: null,
          error: null,
          reason: '',
          sig: '',
          key: '',
        };
        if (uiState.weekDialog) closeWeekDialog(false, true);
      }
      lastLeague = league;

      const recapInput = input.recap && typeof input.recap === 'object' ? input.recap : null;
      if (recapInput) {
        latestRecap = {
          status: recapInput.status || (recapInput.doc ? 'ready' : 'idle'),
          doc: recapInput.doc || null,
          error: recapInput.error || null,
        };
      }
      const snapshotInput =
        input.snapshot && typeof input.snapshot === 'object' ? input.snapshot : null;
      if (snapshotInput) {
        latestSnapshot = {
          status: snapshotInput.status || (snapshotInput.doc ? 'ready' : 'idle'),
          doc: snapshotInput.doc || null,
          error: snapshotInput.error || null,
        };
      }
      const referenceInput =
        input.reference && typeof input.reference === 'object' ? input.reference : null;
      if (referenceInput) {
        latestReference = {
          status: referenceInput.status || (referenceInput.doc ? 'ready' : 'idle'),
          doc: referenceInput.doc || null,
          error: referenceInput.error || null,
        };
      }
      const baseInput =
        input.baseList && typeof input.baseList === 'object' ? input.baseList : null;
      if (baseInput) {
        latestBase = {
          status: baseInput.status || (baseInput.doc ? 'ready' : 'idle'),
          doc: baseInput.doc || null,
          error: baseInput.error || null,
        };
      } else if (!latestBase || latestBase.status === 'idle') {
        latestBase = { status: 'idle', doc: null, error: null };
      }
      const baseDoc = latestBase.status === 'ready' ? latestBase.doc : null;
      if (baseDoc !== baseDocRef) {
        baseDocRef = baseDoc;
        baseModel = null;
        if (baseDoc && baseMod) {
          try {
            baseModel = baseMod.buildBaseRows(baseDoc);
          } catch (_err) {
            baseModel = null;
          }
        }
        teamSignature = '';
      }
      if (latestBase.status === 'ready' && !baseModel) {
        latestBase = {
          status: 'error',
          doc: null,
          error: baseMod ? baseMod.makeError('schema', '基础名单解析失败') : new Error('schema'),
        };
      }

      const entry = index?.scoringByLeague?.[league];
      const leagueName = input.leagueName || entry?.shortName || entry?.name || league;
      const byeWeeks = input.byeWeeks && typeof input.byeWeeks === 'object' ? input.byeWeeks : null;
      if (byeWeeks !== byeCacheDoc) {
        byeCacheDoc = byeWeeks;
        byeCacheMap = byeWeeks ? buildByeMap(byeWeeks) : {};
      }
      const built = buildCenterRows(index?.roster, {
        league,
        getScore: input.getScore,
        byeByTeam: byeCacheMap,
      });
      const ranked = assignRanks(built.rows);
      const identityIndex =
        identity && typeof identity.getIdentityIndex === 'function' && Array.isArray(index?.roster)
          ? identity.getIdentityIndex(index.roster)
          : null;
      const posCounts = {};
      for (const row of ranked) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
      latestModel = {
        index,
        league,
        leagueName,
        rulesState: input.rulesState || 'loading',
        rulesMode: input.rulesMode || 'none',
        rulesVersion: String(input.rulesVersion || ''),
        rulesSource: String(input.rulesSource || ''),
        season: index?.season ?? null,
        weeksReg: index?.weeksReg || [],
        rows: ranked,
        anomalies: built.anomalies.length,
        posCounts,
        identityIndex,
        eligibilityScope:
          input.eligibilityScope && typeof input.eligibilityScope === 'object'
            ? input.eligibilityScope
            : null,
      };
      loadError = '';
      render();
    }

    function showLoadError(message) {
      loadError = String(message || '无法读取图鉴索引，请重试。');
      latestModel = null;
      renderLoadError();
      return loadError;
    }

    function restore(view) {
      if (!view || typeof view !== 'object') return;
      if (refs.tableWrap) refs.tableWrap.scrollLeft = Number(view.offset) || 0;
      const material = el('center-material');
      if (material) material.open = !!view.material;
      const y = Number(view.scrollY);
      if (Number.isFinite(y) && y > 0 && typeof root.scrollTo === 'function') root.scrollTo(0, y);
      const focusId = String(view.focusId || '');
      if (!focusId || !refs.body || typeof refs.body.querySelector !== 'function') return;
      const safeId = focusId.replace(/["\\]/g, '');
      let link = refs.body.querySelector(`[data-center-player-id="${safeId}"]`);
      if (!link && refs.recapPanel && typeof refs.recapPanel.querySelector === 'function') {
        link = refs.recapPanel.querySelector(`[data-center-player-id="${safeId}"]`);
      }
      if (link && typeof link.focus === 'function') link.focus({ preventScroll: true });
    }

    emit();

    function getViewState() {
      if (!viewEnabled) return null;
      const weeklyDoc = ctrl.latestWeekly.doc;
      const weeklyVisible = Boolean(currentViewNeedsWeekly());
      const dlg = uiState.weekDialog;
      const record = dlg && weeklyDoc && weeklyDoc.byKey ? weeklyDoc.byKey[dlg.key] : null;
      return {
        positions: uiState.positions.slice(),
        currentId: viewStore.getCurrentId(),
        defaultId: viewStore.getDefaultId(),
        currentView: currentViewModel(),
        menuOpen: Boolean(uiState.viewMenuOpen),
        editorOpen: Boolean(uiState.viewEditor),
        draft: uiState.viewEditor
          ? { ...uiState.viewEditor, cols: uiState.viewEditor.cols.slice() }
          : null,
        sortKey: uiState.sortKey,
        sortDir: uiState.sortDir,
        boardAllowed: viewBoardAllowed(),
        warnings: viewStore.getWarnings(),
        notice: viewStore.getNotice(),
        weekly: {
          visible: weeklyVisible,
          status: ctrl.latestWeekly.status,
          reason: ctrl.latestWeekly.reason || '',
          key: ctrl.latestWeekly.key || '',
          docOk: Boolean(weeklyDoc && weeklyDoc.ok !== false),
          docLeague: weeklyDoc?.league || '',
          docSeason: weeklyDoc?.season ?? null,
          settledWeeks: Array.isArray(weeklyDoc?.settledWeeks)
            ? weeklyDoc.settledWeeks.slice()
            : [],
          records: Number(weeklyDoc?.totals?.records) || 0,
          sourceLabel: weeklyDoc?.sourceLabel || '',
          rulesSource: weeklyDoc?.rulesSource || '',
          dialogOpen: Boolean(dlg),
          dialogKey: dlg ? dlg.key : '',
          dialogZoom: dlg ? dlg.zoom : null,
          dialogHasRecord: Boolean(record),
        },
      };
    }

    return { update, showLoadError, restore, getViewState };
  }

  const api = {
    searchExtras,
    POS_ORDER,
    SUBPOS_ORDER,
    COLUMNS,
    DEFAULT_SORT,
    SCOPE_ATLAS,
    SCOPE_BASE,
    SCOPE_BOARD,
    SCOPE_RECAP,
    SCOPE_RANK,
    PANEL_SCOPES,
    BASE_POS_ORDER,
    BASE_COLUMNS,
    BASE_DEFAULT_SORT,
    normalizeText,
    normalizePositions,
    normalizeEligibilityCodes,
    normalizeScope,
    normalizeRecapLeague,
    normalizePriceSort,
    normalizeDisplayRange,
    isPanelScope,
    normalizeBaseFilter,
    normalizePositionsForScope,
    entityStatus,
    entityStateLabel,
    parseCenterState,
    centerParamsFor,
    buildByeMap,
    subPosApplicable,
    buildCenterRows,
    assignRanks,
    filterCenterRows,
    sortCenterRows,
    weeksLabel,
    rulesStatusText,
    summaryText,
    renderRowMarkup,
    renderBaseRowMarkup,
    createCenterList,
  };
  root.JFFLAtlasCenterList = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
