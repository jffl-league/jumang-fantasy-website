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
    let loadError = '';
    let byeCacheDoc = null;
    let byeCacheMap = {};
    const ctrlCtx = {
      ctrl,
      doc,
      rootEl,
      refs,
      uiState,
      initial,
      injectedStorage,
      followStore,
      viewMod,
      viewEnabled,
      weeklyMod,
      compareMod,
      boardMod,
      snakeMod,
      recapMod,
      identity,
      baseMod,
      options,
      esc,
      SCOPE_ATLAS,
      SCOPE_BASE,
      SCOPE_BOARD,
      SCOPE_RECAP,
      SCOPE_RANK,
      BOARD_SORT_KEYS,
      BOARD_DEFAULT_SORT,
      DEFAULT_SORT,
      BASE_DEFAULT_SORT,
      SNAPSHOT_PAGE,
      defaultDirForScope,
      normalizeScope,
      leagueDisplayName,
      weeksLabel,
      normalizeDisplayRange,
      normalizeBaseFilter,
      normalizePositionsForScope,
      normalizeText,
      filterCenterRows,
      sortCenterRows,
      getLatestModel: () => latestModel,
      getLatestBase: () => latestBase,
      getLatestRecap: () => latestRecap,
      getLatestReference: () => latestReference,
      getBaseModel: () => baseModel,
      getByeCacheMap: () => byeCacheMap,
      getExpandedPosition: () => expandedPosition,
      currentViewNeedsWeekly: () => currentViewNeedsWeekly(),
      currentViewModel: () => currentViewModel(),
      needsDst: () => needsDst(),
      singlePosition: () => singlePosition(),
      viewBoardAllowed: () => viewBoardAllowed(),
      viewTableActive: () => viewTableActive(),
      reconcileViewSort: () => reconcileViewSort(),
      saveScrollPosition: () => saveScrollPosition(),
      restoreScrollPosition: (p) => restoreScrollPosition(p),
      referenceDisplayAllowed: (d) => referenceDisplayAllowed(d),
      activeViewSortKeys: () => activeViewSortKeys(),
      viewFieldIdForSortKey: (k) => viewFieldIdForSortKey(k),
      viewProfileForRow: (r) => viewProfileForRow(r),
      buildBoardDynamicView: (rows) => buildBoardDynamicView(rows),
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
    const compareCtrl = compareCtrlMod.createCompareController(ctrlCtx);
    const boardCtrl = boardCtrlMod.createBoardController(ctrlCtx);
    let teamSignature = '';
    let lastLeague = '';
    let searchTimer = null;
    let snapshotSig = '';
    const savedLeagueFilters = {};
    const searchDelay = Number.isFinite(options.searchDelay) ? Number(options.searchDelay) : 120;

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

    // ===== WB-07 信息视图辅助函数（仅在 viewEnabled 时执行） =====
    let pendingViewFocusSelector = '';

    function viewTableActive() {
      return viewEnabled && (uiState.scope === SCOPE_ATLAS || uiState.scope === SCOPE_BASE);
    }

    function referenceDisplayAllowed(doc) {
      return Boolean(doc && ['preview', 'ok', 'approved'].includes(doc.state));
    }

    function viewBoardAllowed() {
      if (!viewEnabled) return false;
      const doc = latestReference.status === 'ready' ? latestReference.doc : null;
      return referenceDisplayAllowed(doc);
    }

    let expandedPosition = '';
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
        return { ...view, ...viewMod.analysisLayout(view.id, pos, expandedPosition === pos) };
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
    const { weeklyDocUsable, ensureWeeklyLoaded, weeklyOptionsForRow } = weeklyCtrl;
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
      const ctx = getViewProfilesContext();
      const canonical = canonicalCompareKeyOf(row);
      const p = ctx && canonical ? ctx.profilesByKey[canonical] : null;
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
      if (field && field.weekly) opts.weekly = weeklyOptionsForRow(row);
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
              weeklyOption: weeklyOptionsForRow(row),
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
        const doc = weeklyDocUsable() ? ctrl.latestWeekly.doc : null;
        const view = currentViewModel();
        const settled = doc && Array.isArray(doc.settledWeeks) ? doc.settledWeeks : null;
        const cutoffLabel = atlasDst()
          ? 'W1–W14 · D/ST'
          : settled && settled.length
            ? weeksLabel(settled)
            : cutoff;
        const source =
          doc && doc.ok !== false
            ? doc.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则'
            : 'Atlas 逐周分片 × 当前联盟计分规则';
        const reason =
          !doc && ctrl.latestWeekly.reason ? ` · 待就绪：${ctrl.latestWeekly.reason}` : '';
        return `${view?.name || '周分视图'} · ${base} · 统计截止：${cutoffLabel} · 来源：${source}${reason}`;
      }
      return base + (viewBoardAllowed() ? '' : ' · 参考榜未授权（榜单字段显 —）');
    }

    const NAME_TIP_SELECTOR = '.center-player-link, .center-player-static, .center-board-name-btn';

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
      const vw = Number(root.innerWidth) || 0;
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
      const y = Number(root.scrollY);
      let x = null;
      const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
      if (wrap && Number.isFinite(Number(wrap.scrollLeft))) x = Number(wrap.scrollLeft);
      return { y: Number.isFinite(y) ? y : 0, x };
    }

    function restoreScrollPosition(pos) {
      const y = typeof pos === 'number' ? pos : pos && pos.y;
      const x = pos && typeof pos === 'object' ? pos.x : null;
      if (Number.isFinite(y) && typeof root.scrollTo === 'function') root.scrollTo(0, y);
      if (x !== null) {
        const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
        if (wrap) {
          wrap.scrollLeft = x;
          updateViewScrollIndicators();
        }
      }
    }

    // ===== WB-08 周分状态、周表明细弹窗 =====

    const { renderWeeklyStatus, closeWeekDialog, handleWeekClick } = weeklyCtrl;
    function afterActiveViewChanged(emitParams = true) {
      reconcileViewSort();
      uiState.viewMenuOpen = false;
      uiState.scrollHintDismissed = false;
      if (emitParams) emit();
      render();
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

    function onClick(event) {
      const target = event?.target;
      const boardHit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-board-action]')
          : null;
      if (boardHit) {
        handleBoardClick(boardHit, event);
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
        expandedPosition = expandedPosition === singlePosition() ? '' : singlePosition();
        reconcileViewSort();
        render();
        rootEl
          .querySelector?.('[data-center-action="parts-fold"]')
          ?.focus?.({ preventScroll: true });
        return;
      }
      if (action && action.indexOf('weekly-') === 0) {
        if (handleWeekClick(action, hit)) return;
      }
      if (viewEnabled && action && action.indexOf('view-') === 0) {
        handleViewClick(action, hit);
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
        render();
        return;
      }
      if (action === 'close-base-detail') {
        uiState.selectedBaseKey = '';
        uiState.followNotice = '';
        render();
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
        render();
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
        handleCompareToggleAction(key, info, {
          hit,
          forceRemove: action === 'remove-compare',
        });
        return;
      }
      if (action === 'compare-toggle') {
        uiState.compareOpen = !uiState.compareOpen;
        uiState.compareNotice = '';
        render();
        return;
      }
      if (action === 'close-compare') {
        uiState.compareOpen = false;
        render();
        if (refs.compareToggle && typeof refs.compareToggle.focus === 'function') {
          refs.compareToggle.focus({ preventScroll: true });
        }
        return;
      }
      if (action === 'start-compare') {
        openComparePanel(hit);
        return;
      }
      if (action === 'close-compare-panel') {
        closeComparePanel();
        return;
      }
      if (action === 'back-to-select') {
        closeComparePanel({ toSelect: true });
        return;
      }
      if (action === 'clear-compare') {
        if (followStore) {
          followStore.clearCompare();
          uiState.compareNotice = '';
          uiState.followNotice = '已清空对比';
        }
        render();
        return;
      }
      if (action === 'mode') {
        const mode = String(hit.getAttribute('data-center-mode') || '').trim();
        if (viewEnabled && (mode === 'season' || mode === 'draft')) {
          switchShared(mode === 'draft');
          return;
        }
        let next = uiState.scope;
        if (mode === 'season') next = isPanelScope(uiState.scope) ? SCOPE_ATLAS : uiState.scope;
        else if (mode === 'draft') next = isPanelScope(uiState.scope) ? uiState.scope : SCOPE_BOARD;
        if (next === uiState.scope) return;
        applyScopeChange(next);
        emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        return;
      }
      if (action === 'recap-detail') {
        uiState.recapDetailKey =
          String(hit.getAttribute('data-recap-key') || '') ||
          `event:${String(hit.getAttribute('data-recap-detail') || '')}`;
        render();
        return;
      }
      if (action === 'close-recap-detail') {
        uiState.recapDetailKey = '';
        render();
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
          emit();
          render();
        }
        return;
      }
      if (action === 'recap-price-sort') {
        uiState.priceSort = normalizePriceSort(hit.getAttribute('data-recap-sort'));
        emit();
        render();
        return;
      }
      if (action === 'range') {
        uiState.range = normalizeDisplayRange(hit.getAttribute('data-center-range'));
        emit();
        render();
        return;
      }
      if (action === 'sort') {
        const key = hit.getAttribute('data-center-sort-btn');
        const allowedSortKeys = viewEnabled
          ? activeViewSortKeys()
          : sortableKeysForScope(uiState.scope);
        if (!allowedSortKeys.includes(key)) return;
        if (uiState.sortKey === key) uiState.sortDir = uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          uiState.sortKey = key;
          uiState.sortDir = viewEnabled
            ? defaultDirForViewKey(key)
            : defaultDirForScope(uiState.scope, key) || 'asc';
        }
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'scope') {
        const next = normalizeScope(hit.getAttribute('data-center-scope'));
        if (next === SCOPE_ATLAS && isPanelScope(uiState.scope) && viewEnabled) {
          switchShared(true);
          return;
        }
        if (next === uiState.scope) return;
        applyScopeChange(next);
        emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        refocus(hit, selector);
        return;
      }
      if (action === 'base-filter') {
        const next = normalizeBaseFilter(hit.getAttribute('data-center-base-filter'));
        if (next === uiState.baseFilter && !atlasDst()) return;
        if (uiState.scope === SCOPE_ATLAS) {
          if (next === 'dst' || atlasDst()) {
            uiState.positions = [];
            uiState.subPos = 'ALL';
          }
          uiState.selectedBaseKey = '';
        }
        uiState.baseFilter = next;
        if (viewEnabled) reconcileViewSort();
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'pos') {
        expandedPosition = '';
        const pos = String(hit.getAttribute('data-center-pos') || 'ALL').toUpperCase();
        if (atlasDst() && pos !== 'D/ST') uiState.positions = [];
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
        if (viewEnabled) reconcileViewSort();
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'subpos') {
        const sub = String(hit.getAttribute('data-center-subpos') || 'ALL').toUpperCase();
        uiState.subPos = sub === 'ALL' || uiState.subPos === sub ? 'ALL' : sub;
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'clear-search') {
        uiState.query = '';
        if (refs.search) refs.search.value = '';
        emit();
        render();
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
        emit();
        render();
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

    function applyScopeChange(next) {
      uiState.scrollHintDismissed = false;
      const previousScope = uiState.scope;
      uiState.sharedDraft = false;
      uiState.scope = normalizeScope(next);
      uiState.viewMenuOpen = false;
      const sortKeys = viewEnabled ? activeViewSortKeys() : sortableKeysForScope(uiState.scope);
      if (!sortKeys.includes(uiState.sortKey)) {
        const fallback = viewEnabled
          ? defaultViewSortForScope(uiState.scope)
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
        emit();
        render();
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
        emit();
        render();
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
          render();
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
        persistBoardPrefs();
        emit();
        render();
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
          performBoardJump(uiState.snakeDraft.jump || 1, { forceRank: true, keepNotice: true });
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
        emit();
        render();
        return;
      }
      const snakeField = target.getAttribute('data-snake-field');
      if (snakeField && ['teams', 'slot', 'rounds', 'jump'].includes(snakeField)) {
        const raw = String(target.value ?? '').trim();
        const num = raw === '' ? '' : Number(raw);
        uiState.snake = { ...uiState.snake, [snakeField]: num };
        emit();
        render();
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
      emit();
      render();
    }

    function onScroll() {
      if (viewEnabled && !viewNameTipFromFocus) hideViewNameTip();
      if (uiState.scope === SCOPE_BOARD) {
        if (!boardMod || !referenceDisplayAllowed(latestReference.doc)) return;
        if (uiState.boardLimit >= ctrl.boardFilteredTotal) return;
        const docEl = root.document && root.document.documentElement;
        if (!docEl || !Number.isFinite(Number(root.innerHeight))) return;
        const y = Number(root.scrollY) || 0;
        if (y + Number(root.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
          uiState.boardLimit += boardMod.BOARD_PAGE;
          render();
        }
        return;
      }
      if (uiState.scope !== SCOPE_RANK || !uiState.snapshotLimit) return;
      const doc = latestSnapshot && latestSnapshot.status === 'ready' ? latestSnapshot.doc : null;
      if (!doc || doc.state !== 'ok' || !Array.isArray(doc.rows)) return;
      const totalRows = doc.rows.length;
      if (uiState.snapshotLimit >= totalRows) return;
      const docEl = root.document && root.document.documentElement;
      if (!docEl || !Number.isFinite(Number(root.innerHeight))) return;
      const y = Number(root.scrollY) || 0;
      if (y + Number(root.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
        uiState.snapshotLimit += SNAPSHOT_PAGE;
        render();
      }
    }

    const handledViewKeyEvents = typeof WeakSet === 'function' ? new WeakSet() : null;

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
          closeWeekDialog(true);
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
            closeViewEditor(true);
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
            renderViewUi();
            focusViewTrigger();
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
          renderViewUi();
          focusMenuItemRelative(1);
          return;
        }
      }
      if (!uiState.comparePanelOpen) return;
      if (event && event.key === 'Escape') {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        if (typeof event.stopPropagation === 'function') event.stopPropagation();
        closeComparePanel();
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
        renderViewUi();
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
