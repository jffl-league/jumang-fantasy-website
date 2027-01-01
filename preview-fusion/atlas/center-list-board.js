/* Draft board scope, round jumper, and pick-rail controller for center-list. */
(function (root) {
  'use strict';

  function createBoardController(ctx) {
    const {
      SCOPE_ATLAS,
      BOARD_SORT_KEYS,
      defaultDirForScope,
      normalizeScope,
      leagueDisplayName,
      render,
      options,
      uiState,
    } = ctx;
    function boardSeasonValue() {
      return Number(ctx.getLatestModel()?.season) || 2026;
    }

    function boardLeagueKey() {
      return String(ctx.getLatestModel()?.league || ctx.uiState.league || 'elite');
    }

    function persistBoardPrefs() {
      if (!ctx.snakeMod) return false;
      const store = ctx.injectedStorage;
      const ok = ctx.snakeMod.savePrefs(
        store,
        boardSeasonValue(),
        boardLeagueKey(),
        ctx.uiState.snakeDraft,
        ctx.uiState.draftSettingsOpen
      );
      return ok;
    }

    function hydrateBoardPrefs() {
      if (!ctx.snakeMod) return;
      const key = `${boardSeasonValue()}|${boardLeagueKey()}`;
      if (ctx.ctrl.boardPrefsHydratedFor === key) return;
      const store = ctx.injectedStorage;
      const prefs = ctx.snakeMod.loadPrefs(store, boardSeasonValue(), boardLeagueKey());
      if (!ctx.uiState.snakeDraftFromUrl) {
        ctx.uiState.snakeDraft = prefs.settings;
      }
      ctx.uiState.draftSettingsOpen = ctx.uiState.sharedDraft || prefs.settingsOpen;
      ctx.ctrl.boardPrefsHydratedFor = key;
    }

    function buildBoardModel() {
      if (!ctx.boardMod) return null;
      const atlasByEspn = {};
      const rows =
        ctx.getLatestModel() && Array.isArray(ctx.getLatestModel().rows)
          ? ctx.getLatestModel().rows
          : [];
      for (const row of rows) {
        if (row.espnId) atlasByEspn[String(row.espnId)] = row;
      }
      const baseByEspn = {};
      if (ctx.getBaseModel() && Array.isArray(ctx.getBaseModel().rows)) {
        for (const row of ctx.getBaseModel().rows) {
          if (row.espnId && !baseByEspn[String(row.espnId)]) baseByEspn[String(row.espnId)] = row;
        }
      }
      const doc = ctx.getLatestReference().status === 'ready' ? ctx.getLatestReference().doc : null;
      const enriched = doc
        ? ctx.boardMod.enrichRows(doc, { atlasByEspn, baseByEspn, byeMap: ctx.getByeCacheMap() })
        : [];
      ctx.ctrl.latestBoardEnriched = enriched;
      let view = ctx.boardMod.buildBoardView(enriched, {
        range: ctx.uiState.boardRange,
        positions: ctx.uiState.positions,
        team: ctx.uiState.team,
        query: ctx.uiState.query,
        refRound: ctx.uiState.boardRefRound,
        byeWeek: ctx.uiState.boardByeWeek,
        followOnly: ctx.uiState.boardFollowOnly,
        followKeys: ctx.followStore ? ctx.followStore.follows() : [],
        sortKey: ctx.uiState.sortKey,
        sortDir: ctx.uiState.sortDir,
        snake: ctx.uiState.snakeDraft,
      });
      // WB-07：非综合信息视图下，非 rank/total 的动态排序键按原值重排 view.rows；
      // view.sortKey 保持原字段键以触发 computePickMarkers 非 rank 排序隐藏签位线。
      const boardDynActive =
        ctx.viewEnabled &&
        ctx.uiState.scope === ctx.SCOPE_BOARD &&
        ctx.currentViewModel().id !== 'general';
      if (
        boardDynActive &&
        ctx.uiState.sortKey !== 'rank' &&
        ctx.uiState.sortKey !== 'total' &&
        ctx.activeViewSortKeys().includes(ctx.uiState.sortKey)
      ) {
        const fid = ctx.viewFieldIdForSortKey(ctx.uiState.sortKey);
        if (fid) {
          view = {
            ...view,
            rows: ctx.viewMod.sortRowsByViewField(
              view.rows,
              fid,
              { dir: ctx.uiState.sortDir },
              (row) => ctx.viewProfileForRow(row),
              { boardAllowed: ctx.viewBoardAllowed(), snake: ctx.uiState.snakeDraft }
            ),
            sortKey: ctx.uiState.sortKey,
          };
        }
      }
      const markers =
        ctx.snakeMod && ctx.referenceDisplayAllowed(doc)
          ? ctx.snakeMod.computePickMarkers(view.rows, ctx.uiState.snakeDraft, {
              sortKey: view.sortKey,
              sortDir: view.sortDir,
              rangeLimit: view.rangeLimit,
            })
          : {
              active: false,
              reason: 'unavailable',
              dir: 1,
              byIndex: new Map(),
              positions: new Map(),
              exactRanks: new Set(),
              count: 0,
            };
      const rail = ctx.snakeMod
        ? ctx.snakeMod.buildPickRail(ctx.uiState.snakeDraft, view.rangeLimit)
        : { buttons: [], rangeLimit: view.rangeLimit, enabledCount: 0, disabledCount: 0 };
      return { view, markers, rail, enriched };
    }

    function switchShared(draft) {
      if (ctx.uiState.scope !== SCOPE_ATLAS) ctx.applyScopeChange(SCOPE_ATLAS);
      ctx.uiState.sharedDraft = draft;
      ctx.uiState.sortKey = 'rank';
      ctx.uiState.sortDir = 'asc';
      ctx.uiState.boardNotice = '';
      ctx.uiState.conflictAction = null;
      if (draft) {
        hydrateBoardPrefs();
        ctx.uiState.draftSettingsOpen = true;
      }
      ctx.emit();
      render();
      options.onScopeChange?.(SCOPE_ATLAS);
    }
    ctx.ctrl.sharedMarkers = null;
    function draftLimit() {
      return ctx.uiState.boardRange === 500 || ctx.uiState.boardRange === 'all' ? 500 : 400;
    }
    function draftRows(rows) {
      hydrateBoardPrefs();
      const authorized = ctx.viewBoardAllowed();
      const byId = new Map();
      if (authorized)
        for (const r of ctx.getLatestReference().doc.rows || []) {
          if (
            r.espnId &&
            Number.isInteger(r.displayRank) &&
            r.displayRank > 0 &&
            r.displayRank <= draftLimit()
          )
            byId.set(String(r.espnId), r.displayRank);
        }
      return rows.map((r) => {
        const k = byId.get(String(r.espnId)) ?? null;
        return { ...r, rank: k, displayRank: k };
      });
    }
    function draftTools(rows) {
      const maximum = ctx.viewBoardAllowed()
        ? Math.max(
            400,
            ...(ctx.getLatestReference().doc.rows || []).map((r) => Number(r.displayRank) || 0)
          )
        : 400;
      const size = Math.min(draftLimit(), maximum);
      const eligible = rows.filter((r) => r.displayRank != null);
      const ordered = ctx.uiState.sortKey === 'rank' && ctx.uiState.sortDir === 'asc';
      ctx.ctrl.sharedMarkers =
        ordered && ctx.snakeMod && eligible.length
          ? ctx.snakeMod.computePickMarkers(eligible, ctx.uiState.snakeDraft, {
              sortKey: 'rank',
              sortDir: 'asc',
              rangeLimit: size,
            })
          : null;
      if (ctx.refs.draftSetup && ctx.boardMod && ctx.snakeMod) {
        ctx.refs.draftSetup.hidden = false;
        const choices =
          maximum > 400
            ? '<div class="center-board-ranges" role="group" aria-label="选秀排名范围">' +
              [400, 500]
                .map(
                  (n) =>
                    `<button type="button" class="atlas-sub-pill center-range-pill" data-board-action="board-range" data-board-range="${n}" aria-pressed="${draftLimit() === n}">前 ${n}</button>`
                )
                .join('') +
              '</div>'
            : '';
        ctx.refs.draftSetup.innerHTML =
          choices +
          ctx.boardMod.renderRailAndSettings({
            snake: ctx.uiState.snakeDraft,
            settingsOpen: ctx.uiState.draftSettingsOpen,
            snakeError: ctx.uiState.snakeError,
            rail: ctx.snakeMod.buildPickRail(ctx.uiState.snakeDraft, size),
            boardNotice:
              ctx.uiState.boardNotice ||
              (!ctx.viewBoardAllowed()
                ? '参考榜未就绪，选秀排名和签位线暂不可用'
                : !ordered
                  ? '点击选秀模式恢复选秀顺序和签位线'
                  : ''),
          });
      }
      if (ctx.refs.summary)
        ctx.refs.summary.textContent =
          leagueDisplayName(ctx.getLatestModel()) +
          ' · 2026 选秀 · ' +
          rows.length +
          ' 项 · ' +
          (ctx.viewBoardAllowed()
            ? '历史参考榜匹配 ' + eligible.length + ' 项，未匹配保留原名单并显示 —'
            : '暂无授权参考榜，排名显示 —');
    }
    function pickLine(i, colspan) {
      return (ctx.ctrl.sharedMarkers?.byIndex.get(i) || [])
        .map(
          (m) =>
            `<tr class="center-board-pick-line myPick" id="${ctx.esc(m.id)}"><td colspan="${colspan}"><div class="center-board-pick-line-inner"><b>${ctx.esc(m.label)}</b>${m.exact ? '' : '<i>当前名单未显示该签位</i>'}</div></td></tr>`
        )
        .join('');
    }
    function renderBoardScope() {
      hydrateBoardPrefs();
      const setupHost = ctx.refs.draftSetup;
      const panelHost = ctx.refs.recapPanel;
      const built = buildBoardModel();
      if (!ctx.boardMod || !built) {
        if (setupHost) {
          setupHost.hidden = true;
          setupHost.innerHTML = '';
        }
        if (panelHost) {
          panelHost.hidden = false;
          panelHost.innerHTML =
            '<p class="center-recap-empty">2026 选秀历史参考榜组件未能加载，请刷新重试。</p>';
        }
        return;
      }
      const { view, markers, rail } = built;
      const sig = [
        boardLeagueKey(),
        ctx.uiState.query,
        ctx.uiState.positions.join(','),
        ctx.uiState.team,
        ctx.uiState.sortKey,
        ctx.uiState.sortDir,
        ctx.uiState.boardRange,
        ctx.uiState.boardRefRound,
        ctx.uiState.boardByeWeek,
        ctx.uiState.boardFollowOnly,
      ].join('|');
      if (sig !== ctx.ctrl.boardSig) {
        ctx.ctrl.boardSig = sig;
        ctx.uiState.boardLimit = ctx.boardMod.BOARD_PAGE;
      }
      ctx.ctrl.boardFilteredTotal = view.rows.length;
      const limit = Math.max(
        ctx.boardMod.BOARD_PAGE,
        Math.min(
          ctx.uiState.boardLimit || ctx.boardMod.BOARD_PAGE,
          Math.max(view.rows.length, ctx.boardMod.BOARD_PAGE)
        )
      );
      const visibleRows = view.rows.slice(0, limit);
      const detailBase =
        ctx.ctrl.latestBoardEnriched.find((r) => r.espnId === ctx.uiState.boardDetailEspn) || null;
      const detailRow = detailBase
        ? {
            ...detailBase,
            refRound: ctx.snakeMod
              ? ctx.snakeMod.roundAt(
                  detailBase.displayRank,
                  ctx.uiState.snakeDraft.teams,
                  ctx.uiState.snakeDraft.rounds
                )
              : null,
            refRoundLabel: (() => {
              const r = ctx.snakeMod
                ? ctx.snakeMod.roundAt(
                    detailBase.displayRank,
                    ctx.uiState.snakeDraft.teams,
                    ctx.uiState.snakeDraft.rounds
                  )
                : null;
              return r === null ? '轮外' : `R${r}`;
            })(),
          }
        : null;
      if (setupHost) {
        setupHost.hidden = false;
        setupHost.innerHTML =
          ctx.getLatestReference().doc && ctx.referenceDisplayAllowed(ctx.getLatestReference().doc)
            ? ctx.boardMod.renderRailAndSettings({
                snake: ctx.uiState.snakeDraft,
                settingsOpen: ctx.uiState.draftSettingsOpen,
                snakeError: ctx.uiState.snakeError,
                rail,
                boardNotice: ctx.uiState.boardNotice,
                conflictAction: ctx.uiState.conflictAction,
              })
            : '';
      }
      const prevBoardWrap =
        typeof ctx.rootEl.querySelector === 'function'
          ? ctx.rootEl.querySelector('.center-board-wrap')
          : null;
      const prevBoardScrollLeft =
        prevBoardWrap && Number.isFinite(Number(prevBoardWrap.scrollLeft))
          ? Number(prevBoardWrap.scrollLeft)
          : null;
      if (panelHost) {
        panelHost.hidden = false;
        panelHost.innerHTML = ctx.boardMod.renderBoardPanel({
          status: ctx.getLatestReference().status,
          doc: ctx.getLatestReference().doc,
          error: ctx.getLatestReference().error,
          view,
          visibleRows,
          markers,
          rail,
          snake: ctx.uiState.snakeDraft,
          settingsOpen: ctx.uiState.draftSettingsOpen,
          snakeError: ctx.uiState.snakeError,
          boardNotice: ctx.uiState.boardNotice,
          conflictAction: ctx.uiState.conflictAction,
          focusedRound: ctx.uiState.focusedBoardRound,
          focusedPick: ctx.uiState.focusedBoardPick,
          detailRow,
          compareOpen: ctx.uiState.compareOpen,
          followList: ctx.followStore ? ctx.followStore.follows() : [],
          compareList: ctx.followStore ? ctx.followStore.compares() : [],
          compareNotice: ctx.uiState.compareNotice,
          dynamicView: ctx.buildBoardDynamicView(visibleRows),
          byeWeekOptions: [
            ...new Set(
              ctx.ctrl.latestBoardEnriched.map((r) => r.bye).filter((w) => Number.isInteger(w))
            ),
          ].sort((a, b) => a - b),
          league: ctx.getLatestModel()?.league || '',
        });
        if (prevBoardScrollLeft !== null && typeof ctx.rootEl.querySelector === 'function') {
          const nextWrap = ctx.rootEl.querySelector('.center-board-wrap');
          if (nextWrap) nextWrap.scrollLeft = prevBoardScrollLeft;
        }
      }
      if (ctx.refs.status) {
        ctx.refs.status.textContent = latestBoardStatusText();
      }
      if (ctx.refs.summary) {
        ctx.refs.summary.textContent =
          view.rangeNotice.kind === 'user_selected_400'
            ? `2026 选秀历史参考榜（历史存档）· 主动选择前 400 · 原榜共 ${view.rankedTotal} 条`
            : view.rangeNotice.kind === 'insufficient_data'
              ? `2026 选秀历史参考榜 · 数据不足（仅 ${view.rankedTotal} 条）`
              : `2026 选秀历史参考榜 · ${view.rangeLabel}范围 · 筛选命中 ${view.rows.length} 人`;
      }
      if (ctx.refs.posTabs) {
        const inRangePool = ctx.ctrl.latestBoardEnriched.filter(
          (r) => r.displayRank && r.displayRank <= view.rangeLimit
        );
        const posCounts = {};
        for (const r of ctx.ctrl.latestBoardEnriched) {
          const key = r.position === 'DST' || r.position === 'D/ST' ? 'D/ST' : r.position;
          posCounts[key] = (posCounts[key] || 0) + 1;
        }
        ctx.renderPosTabs(inRangePool, posCounts);
      }
      if (ctx.refs.subPos) {
        ctx.refs.subPos.hidden = true;
        ctx.refs.subPos.innerHTML = '';
      }
      if (ctx.refs.error) {
        ctx.refs.error.hidden = true;
        ctx.refs.error.innerHTML = '';
      }
      if (ctx.refs.baseFilters) {
        ctx.refs.baseFilters.hidden = true;
        ctx.refs.baseFilters.innerHTML = '';
      }
      if (ctx.refs.baseDetail) {
        ctx.refs.baseDetail.hidden = true;
        ctx.refs.baseDetail.innerHTML = '';
      }
      ctx.renderSources();
      ctx.renderHighlightNote([]);
      ctx.syncTeamOptions(
        ctx.ctrl.latestBoardEnriched.map((r) => ({
          team: r.currentTeam !== '—' ? r.currentTeam : r.archiveTeam,
        }))
      );
      if (ctx.refs.team && ctx.uiState.team !== 'ALL') ctx.refs.team.value = ctx.uiState.team;
      ctx.updateClearButtons(ctx.SCOPE_BOARD);
      ctx.renderCompareTray();
      if (
        !ctx.ctrl.boardAutoJumpDone &&
        ctx.initial.boardJumpFromUrl &&
        ctx.referenceDisplayAllowed(ctx.getLatestReference().doc)
      ) {
        ctx.ctrl.boardAutoJumpDone = true;
        const targetRound = ctx.uiState.snakeDraft.jump || 1;
        setTimeout(() => {
          if (ctx.uiState.scope === ctx.SCOPE_BOARD)
            performBoardJump(targetRound, { forceRank: ctx.uiState.sortKey === 'rank' });
        }, 0);
      }
    }

    function latestBoardStatusText() {
      if (ctx.getLatestReference().status === 'error')
        return '2026 选秀历史参考榜读取失败（可点击重试，不影响选秀复盘与图鉴）';
      if (ctx.getLatestReference().status !== 'ready' || !ctx.getLatestReference().doc)
        return '正在读取 2026 选秀历史参考榜…';
      const st = ctx.getLatestReference().doc.state;
      if (st === 'approved')
        return `2026 选秀历史参考榜 · 项目内部批准版本（仅限内部测试与受控验收）· ${ctx.getLatestReference().doc.availableCount ?? 0} 人`;
      if (st === 'preview')
        return `本地隔离预览 · 2026 选秀历史参考榜 ${ctx.getLatestReference().doc.availableCount ?? 0} 人（非正式发布）`;
      if (st === 'ok')
        return `2026 选秀历史参考榜已加载 · ${ctx.getLatestReference().doc.availableCount ?? 0} 人`;
      if (ctx.getLatestReference().doc.reason === 'reference_approval_expired')
        return '2026 选秀历史参考榜临时批准已到期，等待重新审核';
      return '2026 选秀历史参考榜暂未开放展示';
    }

    function scrollBoardToRound(round, pick, exact) {
      const lineEl =
        ctx.doc && typeof ctx.doc.getElementById === 'function'
          ? ctx.doc.getElementById(`board-pick-${round}`)
          : null;
      const railEl =
        ctx.doc && typeof ctx.doc.getElementById === 'function'
          ? ctx.doc.getElementById('center-pick-rail')
          : null;
      if (railEl && typeof railEl.querySelector === 'function') {
        const btn = railEl.querySelector(`[data-board-round="${round}"]`);
        if (
          btn &&
          typeof btn.getBoundingClientRect === 'function' &&
          typeof railEl.getBoundingClientRect === 'function'
        ) {
          const a = railEl.getBoundingClientRect();
          const b = btn.getBoundingClientRect();
          if ((b.left < a.left || b.right > a.right) && a.width > 0) {
            railEl.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
          }
        }
      }
      if (!lineEl || typeof lineEl.getBoundingClientRect !== 'function') return;
      const instantTo = (y) => {
        if (typeof root.scrollTo !== 'function') return;
        try {
          root.scrollTo({ top: Math.max(0, y), left: 0, behavior: 'instant' });
        } catch (_err) {
          root.scrollTo(0, Math.max(0, y));
        }
      };
      const instantBy = (dy) => {
        if (Math.abs(dy) < 1 || typeof root.scrollBy !== 'function') return;
        try {
          root.scrollBy({ top: dy, left: 0, behavior: 'instant' });
        } catch (_err) {
          root.scrollBy(0, dy);
        }
      };
      const computeStickyTop = () => {
        const tableEl = typeof lineEl.closest === 'function' ? lineEl.closest('table') : null;
        const thead =
          tableEl && typeof tableEl.querySelector === 'function'
            ? tableEl.querySelector('thead')
            : null;
        const theadH = thead && Number.isFinite(thead.offsetHeight) ? thead.offsetHeight : 40;
        let headerBottom = 0;
        if (ctx.doc && typeof ctx.doc.querySelector === 'function') {
          const headerEl = ctx.doc.querySelector('header');
          if (headerEl && typeof headerEl.getBoundingClientRect === 'function') {
            const hr = headerEl.getBoundingClientRect();
            if (hr.top <= 1 && hr.bottom > 0) headerBottom = hr.bottom;
          }
        }
        return Math.max(0, theadH || 0, headerBottom || 0);
      };
      const adjust = () => {
        const currentLine =
          ctx.doc && typeof ctx.doc.getElementById === 'function'
            ? ctx.doc.getElementById(`board-pick-${round}`)
            : lineEl;
        if (!currentLine || typeof currentLine.getBoundingClientRect !== 'function') return;
        const winHeight = Number(root.innerHeight) || 900;
        const trayH =
          ctx.refs.compareTray && !ctx.refs.compareTray.hidden
            ? Number(ctx.refs.compareTray.offsetHeight) || 96
            : 0;
        const bottomReserve = trayH ? trayH + 24 : 0;
        const effectiveBottom = Math.max(240, winHeight - bottomReserve);
        const stickyTop = computeStickyTop();
        const space = Math.max(0, effectiveBottom - stickyTop - 68);
        const dest =
          (Number(root.scrollY) || 0) +
          currentLine.getBoundingClientRect().top -
          stickyTop -
          space * 0.43;
        instantTo(dest);
        if (exact) {
          const prevRow = ctx.doc.querySelector
            ? ctx.doc.querySelector(`tr.center-board-row[data-display-rank="${pick - 1}"]`)
            : null;
          const nextRow = ctx.doc.querySelector
            ? ctx.doc.querySelector(`tr.center-board-row[data-display-rank="${pick + 1}"]`)
            : null;
          if (nextRow && nextRow.getBoundingClientRect().bottom > effectiveBottom - 8) {
            instantBy(nextRow.getBoundingClientRect().bottom - effectiveBottom + 16);
          }
          if (prevRow && prevRow.getBoundingClientRect().top < stickyTop + 8) {
            instantBy(prevRow.getBoundingClientRect().top - stickyTop - 12);
          }
        }
      };
      adjust();
      if (typeof root.requestAnimationFrame === 'function') {
        root.requestAnimationFrame(() => adjust());
      }
    }

    function performBoardJump(round, opts = {}) {
      if (!ctx.snakeMod || !ctx.boardMod) return false;
      const r = Number(round);
      const s = ctx.uiState.snakeDraft;
      if (!Number.isInteger(r) || r < 1 || r > s.rounds) {
        ctx.uiState.boardNotice = `第 ${round} 轮超出当前设定轮次（1–${s.rounds} 轮）。`;
        ctx.uiState.conflictAction = null;
        render();
        return false;
      }
      const p = ctx.snakeMod.pickAt(r, s.teams, s.slot);
      const viewState = buildBoardModel();
      const rangeLimit = viewState ? viewState.view.rangeLimit : 400;
      if (p === null || p > rangeLimit) {
        ctx.uiState.boardNotice = `第 ${r} 轮签位（总第 ${p} 签）超出当前前 ${rangeLimit} 展示范围，无法定位；签位仍按公式计算，未虚构球员。`;
        ctx.uiState.conflictAction =
          rangeLimit < 500 && p <= 500
            ? { action: 'expand-range-500-jump', round: r, label: `切至前 500 并定位第 ${r} 轮` }
            : null;
        render();
        return false;
      }
      if (!opts.forceRank && ctx.uiState.sortKey !== 'rank') {
        ctx.uiState.boardNotice = `当前按赛季总分排序，个人签位红线与定位已隐藏（第 ${r} 轮 · 总第 ${p} 签）。是否恢复参考排名排序？`;
        ctx.uiState.conflictAction = {
          action: 'ctx.restore-rank-jump',
          round: r,
          label: '恢复参考排名并跳转',
        };
        render();
        return false;
      }
      const built = buildBoardModel();
      const markers = built ? built.markers : null;
      const atIndex = markers && markers.positions ? markers.positions.get(r) : undefined;
      ctx.uiState.snakeDraft = { ...s, jump: r };
      persistBoardPrefs();
      if (atIndex === undefined) {
        ctx.uiState.focusedBoardRound = null;
        ctx.uiState.focusedBoardPick = null;
        ctx.uiState.boardNotice = `第 ${r} 轮（总第 ${p} 签）在当前展示范围或筛选条件下无可见位置（整轮无结果时不绘制虚假红线）。`;
        ctx.uiState.conflictAction = {
          action: 'resolve-board-filters-jump',
          round: r,
          label: '解除筛选并跳转',
        };
        render();
        return false;
      }
      const listAt = markers.byIndex.get(atIndex) || [];
      const marker = listAt.find((m) => m.round === r);
      const exact = Boolean(marker && marker.exact);
      ctx.emit();
      ctx.uiState.focusedBoardRound = r;
      ctx.uiState.focusedBoardPick = p;
      ctx.uiState.snakeError = '';
      ctx.uiState.boardLimit = Math.max(
        ctx.uiState.boardLimit || 0,
        Math.min(built.view.rows.length, atIndex + 16)
      );
      if (!exact) {
        ctx.uiState.boardNotice = `第 ${r} 轮 · 总第 ${p} 签的原始名次已被当前筛选排除（红线处标记「该名次已筛除」，不给相邻球员误加高亮）。`;
        ctx.uiState.conflictAction = {
          action: 'resolve-board-filters-jump',
          round: r,
          label: '解除筛选并查看该球员',
        };
      } else {
        if (!opts.keepNotice) ctx.uiState.boardNotice = '';
        ctx.uiState.conflictAction = null;
      }
      render();
      scrollBoardToRound(r, p, exact);
      return true;
    }

    function resolveBoardFiltersForRound(round) {
      ctx.uiState.positions = [];
      ctx.uiState.team = 'ALL';
      ctx.uiState.query = '';
      ctx.uiState.boardRefRound = 'ALL';
      ctx.uiState.boardByeWeek = null;
      ctx.uiState.boardFollowOnly = false;
      ctx.uiState.sortKey = 'rank';
      ctx.uiState.sortDir = 'asc';
      ctx.uiState.boardNotice = '';
      ctx.uiState.conflictAction = null;
      if (ctx.refs.search) ctx.refs.search.value = '';
      if (ctx.refs.team) ctx.refs.team.value = 'ALL';
      if (Number.isInteger(round) && ctx.snakeMod) {
        const p = ctx.snakeMod.pickAt(
          round,
          ctx.uiState.snakeDraft.teams,
          ctx.uiState.snakeDraft.slot
        );
        const curLimit = ctx.uiState.boardRange === 'all' ? 500 : Number(ctx.uiState.boardRange);
        if (p !== null && p > curLimit && p <= 500) ctx.uiState.boardRange = 500;
      }
    }

    function handleBoardClick(hit, event) {
      const action = hit.getAttribute('data-board-action');
      if (action === 'toggle-settings') {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        ctx.uiState.draftSettingsOpen = !ctx.uiState.draftSettingsOpen;
        persistBoardPrefs();
        render();
        return;
      }
      if (action === 'rail-prev' || action === 'rail-next') {
        const railEl =
          ctx.doc && typeof ctx.doc.getElementById === 'function'
            ? ctx.doc.getElementById('center-pick-rail')
            : null;
        if (railEl) {
          const delta = action === 'rail-prev' ? -280 : 280;
          if (typeof railEl.scrollBy === 'function')
            railEl.scrollBy({ left: delta, behavior: 'smooth' });
          else railEl.scrollLeft = (railEl.scrollLeft || 0) + delta;
        }
        return;
      }
      if (action === 'jump-pick' && ctx.uiState.sharedDraft) {
        const round = Number(hit.getAttribute('data-board-round'));
        ctx.uiState.snakeDraft = { ...uiState.snakeDraft, jump: round };
        persistBoardPrefs();
        ctx.uiState.sortKey = 'rank';
        ctx.uiState.sortDir = 'asc';
        ctx.uiState.boardNotice = '';
        render();
        const target = ctx.doc?.getElementById('board-pick-' + round);
        if (target) {
          target.scrollIntoView?.({ block: 'center' });
          target.classList?.add('is-focused');
        } else {
          ctx.uiState.boardNotice = '当前名单没有该轮可定位的参考排名';
          render();
        }
        return;
      }
      if (action === 'jump-pick') {
        performBoardJump(Number(hit.getAttribute('data-board-round')));
        return;
      }
      if (action === 'ctx.restore-rank' || action === 'ctx.restore-rank-jump') {
        ctx.uiState.sortKey = 'rank';
        ctx.uiState.sortDir = 'asc';
        ctx.uiState.boardNotice = '';
        ctx.uiState.conflictAction = null;
        ctx.emit();
        if (action === 'ctx.restore-rank-jump')
          performBoardJump(Number(hit.getAttribute('data-board-round')), { forceRank: true });
        else render();
        return;
      }
      if (action === 'expand-range-500-jump') {
        ctx.uiState.boardRange = 500;
        ctx.emit();
        performBoardJump(Number(hit.getAttribute('data-board-round')), {
          forceRank: ctx.uiState.sortKey === 'rank',
        });
        return;
      }
      if (action === 'resolve-board-filters-jump') {
        const r = Number(hit.getAttribute('data-board-round'));
        resolveBoardFiltersForRound(r);
        ctx.emit();
        performBoardJump(r, { forceRank: true });
        return;
      }
      if (action === 'clear-board-filters') {
        ctx.uiState.positions = [];
        ctx.uiState.team = 'ALL';
        ctx.uiState.query = '';
        ctx.uiState.boardRefRound = 'ALL';
        ctx.uiState.boardByeWeek = null;
        ctx.uiState.boardFollowOnly = false;
        ctx.uiState.boardNotice = '';
        ctx.uiState.conflictAction = null;
        if (ctx.refs.search) ctx.refs.search.value = '';
        if (ctx.refs.team) ctx.refs.team.value = 'ALL';
        ctx.emit();
        render();
        return;
      }
      if (action === 'board-range') {
        ctx.uiState.boardRange = ctx.boardMod.normalizeBoardRange(
          hit.getAttribute('data-board-range')
        );
        ctx.uiState.boardNotice = '';
        ctx.uiState.conflictAction = null;
        ctx.emit();
        render();
        return;
      }
      if (action === 'sort') {
        const key = hit.getAttribute('data-board-sort');
        if (!BOARD_SORT_KEYS.includes(key)) return;
        if (ctx.uiState.sortKey === key)
          ctx.uiState.sortDir = ctx.uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          ctx.uiState.sortKey = key;
          ctx.uiState.sortDir = defaultDirForScope(ctx.SCOPE_BOARD, key) || 'asc';
        }
        ctx.uiState.focusedBoardRound = null;
        ctx.emit();
        render();
        return;
      }
      if (action === 'follow-only') {
        ctx.uiState.boardFollowOnly = !ctx.uiState.boardFollowOnly;
        ctx.emit();
        render();
        return;
      }
      if (action === 'goto-scope') {
        const next = normalizeScope(hit.getAttribute('data-board-scope'));
        ctx.applyScopeChange(next);
        ctx.emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        return;
      }
      if (action === 'detail') {
        ctx.uiState.boardDetailEspn = String(hit.getAttribute('data-board-key') || '');
        render();
        return;
      }
      if (action === 'close-detail') {
        ctx.uiState.boardDetailEspn = '';
        render();
        return;
      }
      if (action === 'retry') {
        if (typeof options.onRetryReference === 'function') options.onRetryReference();
      }
    }

    return {
      boardSeasonValue,
      boardLeagueKey,
      persistBoardPrefs,
      hydrateBoardPrefs,
      buildBoardModel,
      switchShared,
      draftLimit,
      draftRows,
      draftTools,
      pickLine,
      renderBoardScope,
      latestBoardStatusText,
      scrollBoardToRound,
      performBoardJump,
      resolveBoardFiltersForRound,
      handleBoardClick,
    };
  }

  const api = { createBoardController };
  root.JFFLAtlasCenterListBoard = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
