/* Weekly scoring loader, status bar, and detail dialog controller for center-list. */
(function (root) {
  'use strict';

  function createWeeklyController(ctx) {
    function weeklySig() {
      if (!ctx.getLatestModel()) return '';
      return [
        ctx.getLatestModel().league || '',
        ctx.getLatestModel().season ?? '',
        ctx.getLatestModel().rulesState || '',
        ctx.getLatestModel().rulesMode || '',
        ctx.getLatestModel().rulesVersion || '',
        ctx.needsDst() ? 'dst14' : 'personal',
      ].join('|');
    }

    function weeklyRulesStatus() {
      if (!ctx.getLatestModel()) return { status: 'idle', reason: '名录尚未载入' };
      if (ctx.getLatestModel().rulesState === 'ready') return null;
      if (
        ctx.getLatestModel().rulesState === 'unavailable' ||
        ctx.getLatestModel().rulesState === 'error'
      ) {
        return {
          status: 'unavailable',
          reason: '当前联盟计分规则不可用：未计算周分（不套用默认规则），周字段显示 —',
        };
      }
      return {
        status: 'loading',
        reason: '正在读取当前联盟计分规则，周分尚未加载（周字段暂显 —）…',
      };
    }

    function weeklyDocUsable() {
      return Boolean(
        ctx.ctrl.latestWeekly.status === 'ready' &&
        ctx.ctrl.latestWeekly.doc &&
        ctx.ctrl.latestWeekly.doc.ok !== false
      );
    }

    function ensureWeeklyLoaded() {
      if (!ctx.currentViewNeedsWeekly() || !ctx.getLatestModel()) return;
      const sig = weeklySig();
      const pre = weeklyRulesStatus();
      if (pre) {
        if (ctx.ctrl.latestWeekly.status !== pre.status || ctx.ctrl.latestWeekly.sig !== sig) {
          ctx.ctrl.weeklyToken += 1;
          ctx.ctrl.latestWeekly = {
            status: pre.status,
            doc: null,
            error: null,
            reason: pre.reason,
            sig,
            key: '',
          };
        }
        return;
      }
      if (
        ctx.ctrl.latestWeekly.sig === sig &&
        ['loading', 'ready', 'error'].includes(ctx.ctrl.latestWeekly.status)
      ) {
        return;
      }
      if (typeof ctx.options.weeklyLoader !== 'function') {
        ctx.ctrl.latestWeekly = {
          status: 'unavailable',
          doc: null,
          error: null,
          reason: '周分加载器未接入（未配置批量周分数据源），周字段显示 —',
          sig,
          key: '',
        };
        return;
      }
      const token = ++ctx.ctrl.weeklyToken;
      const league = ctx.getLatestModel().league;
      ctx.ctrl.latestWeekly = {
        status: 'loading',
        doc: null,
        error: null,
        reason: '',
        sig,
        key: '',
      };
      let promise;
      try {
        promise = Promise.resolve(
          ctx.options.weeklyLoader({
            dst: ctx.needsDst(),
            league,
            season: ctx.getLatestModel().season,
            rulesState: ctx.getLatestModel().rulesState,
            rulesMode: ctx.getLatestModel().rulesMode,
            rulesVersion: ctx.getLatestModel().rulesVersion || '',
            rulesSource: ctx.getLatestModel().rulesSource || '',
            leagueName: ctx.getLatestModel().leagueName,
            weeksReg: ctx.getLatestModel().weeksReg,
          })
        );
      } catch (err) {
        promise = Promise.reject(err);
      }
      promise.then(
        (res) => {
          if (token !== ctx.ctrl.weeklyToken) return;
          if (!ctx.getLatestModel() || ctx.getLatestModel().league !== league) return;
          const doc = res && Object.prototype.hasOwnProperty.call(res, 'doc') ? res.doc : res;
          const key = res && res.key ? String(res.key) : '';
          const errMsg = res && res.error ? String(res.error) : '';
          if (!doc) {
            ctx.ctrl.latestWeekly = {
              status: 'error',
              doc: null,
              error: new Error(errMsg || '周分文档为空'),
              reason: errMsg || '周分文档为空',
              sig,
              key,
            };
          } else if (doc.ok === false) {
            ctx.ctrl.latestWeekly = {
              status: 'ready',
              doc,
              error: null,
              reason: doc.reason || '周分文档未计算',
              sig,
              key,
            };
          } else {
            ctx.ctrl.latestWeekly = { status: 'ready', doc, error: null, reason: '', sig, key };
          }
          ctx.render();
        },
        (err) => {
          if (token !== ctx.ctrl.weeklyToken) return;
          if (!ctx.getLatestModel() || ctx.getLatestModel().league !== league) return;
          ctx.ctrl.latestWeekly = {
            status: 'error',
            doc: null,
            error: err || new Error('周分加载失败'),
            reason: String(err?.message || err || '周分加载失败'),
            sig,
            key: '',
          };
          ctx.render();
        }
      );
    }

    function weeklyOptionsForRow(row) {
      if (!ctx.currentViewNeedsWeekly()) return null;
      const doc = ctx.ctrl.latestWeekly.status === 'ready' ? ctx.ctrl.latestWeekly.doc : null;
      const usable = Boolean(doc && doc.ok !== false);
      const teamRecord = usable && ctx.needsDst() ? doc.dst?.[row.espnId] : null;
      const record =
        teamRecord && teamRecord.team === row.team
          ? teamRecord
          : usable && ctx.weeklyMod
            ? ctx.weeklyMod.findRecord(doc, row)
            : null;
      return {
        status: ctx.ctrl.latestWeekly.status,
        doc,
        record,
        reason: ctx.ctrl.latestWeekly.reason || (doc && doc.ok === false ? doc.reason : ''),
      };
    }

    function weeklyCaptionHtml() {
      const doc = ctx.ctrl.latestWeekly.doc;
      if (!doc || doc.ok === false) return '';
      const view = ctx.currentViewModel();
      const leagueName = ctx.getLatestModel()?.leagueName || ctx.getLatestModel()?.league || '未知';
      const seasonNum = ctx.getLatestModel()?.season || ctx.viewMod.SEASON;
      const settled = Array.isArray(doc.settledWeeks) ? doc.settledWeeks : [];
      const cutoff = settled.length ? ctx.weeksLabel(settled) : '未知';
      const rulesSource = doc.rulesSource ? `（规则来源：${doc.rulesSource}）` : '';
      return (
        `<p class="center-weekly-caption" data-weekly-caption="1">` +
        `${ctx.esc(view?.name || '周分视图')} · 联盟：${ctx.esc(leagueName)} · ${ctx.esc(String(seasonNum))} 赛季 · ` +
        `统计截止：${ctx.esc(cutoff)}（已结算 ${settled.length} 周）· 来源：${ctx.esc(doc.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则')}${ctx.esc(rulesSource)}` +
        '</p>'
      );
    }

    function renderWeeklyStatus() {
      const host = ctx.refs.weeklyStatus;
      if (!host) return;
      const needed = Boolean(
        ctx.viewEnabled && ctx.currentViewNeedsWeekly() && ctx.viewTableActive()
      );
      if (!needed) {
        if (!host.hidden || host.innerHTML) {
          host.hidden = true;
          host.innerHTML = '';
        }
        return;
      }
      host.hidden = false;
      const status = ctx.ctrl.latestWeekly.status;
      const doc = ctx.ctrl.latestWeekly.doc;
      let html = '';
      if (status === 'ready' && doc && doc.ok !== false) {
        html = ctx.needsDst()
          ? '<p class="center-weekly-caption">' +
            (doc.dst
              ? 'ESPN 2026 · W1–W14 静态快照（不随周报更新） · 32 队各 13 场 · 按当前联盟重算 · 破坏传球仅计抄截，负档位计入扣分'
              : 'D/ST 记录或规则不完整，暂无分项') +
            '</p>'
          : weeklyCaptionHtml();
        const id = ctx.currentViewModel().id;
        const notes = {
          value:
            '同位置当季得分比较 · VORP 按 ' +
            ctx.uiState.snakeDraft.teams +
            ' 队、每队 RB/WR/LB/DB 各 2 人，其他 1 人。第 ' +
            ctx.uiState.snakeDraft.slot +
            ' 顺位 · 选秀设置可调整。W13 ADP 为历史快照，未授权榜单的签位显示 —',
          health:
            '按当前球队已赛场次计算出勤，扣除轮空。未出场 0–1 场为低、2–4 场为中、5 场以上为高。非伤病预测，转队可能影响分母。W13 状态仅供回看。',
          schedule:
            '2026 同位置每场合计允许分 · 1 最易，32 最难。绿色 1–8，红色 25–32，灰色轮空或无评级。选周次查看主客场 · 开局 W1–4，季后赛 W15–17',
        };
        if (notes[id]) html += '<div class="analysis-key">' + ctx.esc(notes[id]) + '</div>';
        if (id === 'breakdown' || id === 'specialist') {
          const pos = ctx.singlePosition();
          html += ctx.viewMod.analysisCaption(id, pos, pos === ctx.getExpandedPosition());
        }
        const anomalies =
          (Number(doc.totals?.conflictEntries) || 0) + (Number(doc.totals?.duplicateEntries) || 0);
        if (anomalies > 0) {
          html += `<p class="center-weekly-note is-warn" data-weekly-note="1">周分去重：同周重复记录 ${ctx.esc(String(doc.totals.duplicateEntries || 0))} 条已去重，冲突记录 ${ctx.esc(String(doc.totals.conflictEntries || 0))} 条已隔离（不重复累加、不计入统计）。</p>`;
        }
      } else if (status === 'ready' && doc && doc.ok === false) {
        html = `<p class="center-weekly-note is-error" data-weekly-note="1">周分未计算：${ctx.esc(doc.reason || '无可靠计分规则')}（周字段显示 —，不套用默认规则）</p>`;
      } else if (status === 'error') {
        html =
          `<p class="center-weekly-note is-error" data-weekly-note="1">周分数据加载失败：${ctx.esc(ctx.ctrl.latestWeekly.reason || '未知错误')}（周字段显示 —，不估算、不反推）` +
          '<button type="button" class="button ghost center-weekly-retry" data-center-action="weekly-retry">重试加载周分</button></p>';
      } else if (status === 'loading') {
        html =
          '<p class="center-weekly-note" data-weekly-note="1">正在按需加载 2026 周分数据（Atlas 8 个位置分片 × 当前联盟规则，仅首次进入周视图时请求）…</p>';
      } else {
        html = `<p class="center-weekly-note is-error" data-weekly-note="1">${ctx.esc(ctx.ctrl.latestWeekly.reason || '周分数据尚未就绪，周字段显示 —')}</p>`;
      }
      host.innerHTML = html;
    }

    function lockWeekDialogBody() {
      if (!ctx.doc.body || !ctx.doc.body.style) return;
      if (ctx.ctrl.weekDialogSavedBodyOverflow === null) {
        ctx.ctrl.weekDialogSavedBodyOverflow = ctx.doc.body.style.overflow || '';
      }
      ctx.doc.body.style.overflow = 'hidden';
    }

    function releaseWeekDialogBodyLock() {
      if (ctx.ctrl.weekDialogSavedBodyOverflow !== null && ctx.doc.body && ctx.doc.body.style) {
        ctx.doc.body.style.overflow = ctx.ctrl.weekDialogSavedBodyOverflow;
        ctx.ctrl.weekDialogSavedBodyOverflow = null;
      }
    }

    function weekDialogSourceLine() {
      const doc = ctx.ctrl.latestWeekly.doc;
      const leagueName = ctx.getLatestModel()?.leagueName || ctx.getLatestModel()?.league || '';
      const base = `Atlas 逐周分片 × ${leagueName || '当前联盟'}计分规则`;
      return doc && doc.rulesSource ? `${base}（规则来源：${doc.rulesSource}）` : base;
    }

    function renderWeekDialog() {
      const host = ctx.refs.weekDialog;
      if (!host) return;
      if (!ctx.uiState.weekDialog || !ctx.weeklyMod || !weeklyDocUsable()) {
        if (!host.hidden || host.innerHTML) {
          host.hidden = true;
          host.innerHTML = '';
        }
        releaseWeekDialogBodyLock();
        return;
      }
      const doc = ctx.ctrl.latestWeekly.doc;
      const record = doc.byKey ? doc.byKey[ctx.uiState.weekDialog.key] : null;
      if (!record) {
        ctx.uiState.weekDialog = null;
        host.hidden = true;
        host.innerHTML = '';
        releaseWeekDialogBodyLock();
        return;
      }
      const body = ctx.weeklyMod.renderWeekDialogHtml(record, {
        zoom: ctx.uiState.weekDialog.zoom,
        season: ctx.getLatestModel()?.season || ctx.viewMod.SEASON,
        docSeason: doc.season,
        sourceLine: weekDialogSourceLine(),
        settledWeeks: doc.settledWeeks || [],
      });
      host.hidden = false;
      host.innerHTML = body;
      lockWeekDialogBody();
      const focusSel = ctx.ctrl.pendingWeekFocusSelector || '[data-center-action="weekly-close"]';
      ctx.ctrl.pendingWeekFocusSelector = '';
      if (typeof host.querySelector === 'function') {
        const target =
          host.querySelector(focusSel) || host.querySelector('[data-center-action="weekly-close"]');
        if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
      }
    }

    function openWeekDialog(key) {
      if (!ctx.weeklyMod || !ctx.refs.weekDialog || !weeklyDocUsable()) return;
      const doc = ctx.ctrl.latestWeekly.doc;
      const record = doc.byKey ? doc.byKey[String(key || '')] : null;
      if (!record) return;
      const pos = ctx.saveScrollPosition();
      ctx.uiState.weekDialog = {
        key: record.key,
        zoom: 1,
        scroll: pos,
        returnFocusKey: record.key,
      };
      ctx.ctrl.pendingWeekFocusSelector = '';
      renderWeekDialog();
    }

    function closeWeekDialog(restoreFocus = true, skipScroll = false) {
      const dlg = ctx.uiState.weekDialog;
      if (!dlg) {
        releaseWeekDialogBodyLock();
        return;
      }
      ctx.uiState.weekDialog = null;
      ctx.ctrl.pendingWeekFocusSelector = '';
      releaseWeekDialogBodyLock();
      if (ctx.refs.weekDialog) {
        ctx.refs.weekDialog.hidden = true;
        ctx.refs.weekDialog.innerHTML = '';
      }
      if (skipScroll) return;
      ctx.restoreScrollPosition(dlg.scroll);
      if (restoreFocus && ctx.rootEl && typeof ctx.rootEl.querySelector === 'function') {
        const safeKey = String(dlg.returnFocusKey || '').replace(/["\\]/g, '');
        const trigger = ctx.rootEl.querySelector(
          `[data-center-action="weekly-open"][data-center-player-key="${safeKey}"]`
        );
        if (trigger && typeof trigger.focus === 'function') {
          trigger.focus({ preventScroll: true });
        }
      }
    }

    function handleWeekClick(action, hit) {
      if (action === 'weekly-open') {
        openWeekDialog(String(hit.getAttribute('data-center-player-key') || ''));
        return true;
      }
      if (action === 'weekly-close' || action === 'weekly-backdrop') {
        closeWeekDialog(true);
        return true;
      }
      if (
        action === 'weekly-zoom-in' ||
        action === 'weekly-zoom-out' ||
        action === 'weekly-zoom-reset'
      ) {
        if (!ctx.uiState.weekDialog) return true;
        const steps = [1, 1.5, 2, 2.5];
        const cur = steps.includes(ctx.uiState.weekDialog.zoom) ? ctx.uiState.weekDialog.zoom : 1;
        const idx = steps.indexOf(cur);
        const next =
          action === 'weekly-zoom-in'
            ? steps[Math.min(steps.length - 1, idx + 1)]
            : action === 'weekly-zoom-out'
              ? steps[Math.max(0, idx - 1)]
              : 1;
        let prevLeft = 0;
        const oldScroll =
          ctx.refs.weekDialog && typeof ctx.refs.weekDialog.querySelector === 'function'
            ? ctx.refs.weekDialog.querySelector('[data-week-chart-scroll="1"]')
            : null;
        if (oldScroll && Number.isFinite(Number(oldScroll.scrollLeft))) {
          prevLeft = Number(oldScroll.scrollLeft);
        }
        ctx.uiState.weekDialog.zoom = next;
        ctx.ctrl.pendingWeekFocusSelector =
          (action === 'weekly-zoom-in' && next >= 2.5) ||
          (action === 'weekly-zoom-out' && next <= 1)
            ? '[data-center-action="weekly-zoom-reset"]'
            : `[data-center-action="${action}"]`;
        renderWeekDialog();
        const newScroll =
          ctx.refs.weekDialog && typeof ctx.refs.weekDialog.querySelector === 'function'
            ? ctx.refs.weekDialog.querySelector('[data-week-chart-scroll="1"]')
            : null;
        if (newScroll && prevLeft > 0) {
          try {
            newScroll.scrollLeft = prevLeft;
          } catch (_err) {
            // 忽略测试桩只读 scrollLeft
          }
        }
        return true;
      }
      if (action === 'weekly-retry') {
        ctx.ctrl.weeklyToken += 1;
        ctx.ctrl.latestWeekly = {
          status: 'idle',
          doc: null,
          error: null,
          reason: '',
          sig: '',
          key: '',
        };
        ctx.render();
        return true;
      }
      return false;
    }

    return {
      weeklySig,
      weeklyRulesStatus,
      weeklyDocUsable,
      ensureWeeklyLoaded,
      weeklyOptionsForRow,
      weeklyCaptionHtml,
      renderWeeklyStatus,
      lockWeekDialogBody,
      releaseWeekDialogBodyLock,
      weekDialogSourceLine,
      renderWeekDialog,
      openWeekDialog,
      closeWeekDialog,
      handleWeekClick,
    };
  }

  const api = { createWeeklyController };
  root.JFFLAtlasCenterListWeekly = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
