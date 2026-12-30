/* JFFL Player Data Center · WB-05 2026 历史参考排名榜（archive_reference）模型、渲染与运行时读取。 */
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
  const snakeMod =
    root.JFFLAtlasCenterSnake ||
    (typeof require === 'function' ? require('./center-snake.js') : null);
  const rangeMod =
    root.JFFLAtlasCenterRange ||
    (typeof require === 'function' ? require('./center-range.js') : null);

  const SCOPE_BOARD = 'board';
  const REFERENCE_URL = '../data/center/draft-reference-2026.json';
  const REFERENCE_SCHEMA = 'jffl-draft-reference-1';
  const BOARD_RANGES = [100, 200, 300, 400, 500];
  const BOARD_DEFAULT_RANGE = 400;
  const BOARD_MAX_DISPLAY = 500;
  const BOARD_PAGE = 120;
  const POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K'];
  const BOARD_POS_FILTERS = [...POS_ORDER, 'D/ST'];
  const EXPECTED_ARCHIVE_COUNT = 400;

  function normalizeBoardRange(value) {
    if (value === 'all' || value === '全部' || value === 0 || value === '0') return 'all';
    const num = Number(value);
    return BOARD_RANGES.includes(num) ? num : BOARD_DEFAULT_RANGE;
  }

  function normalizeBoardRefRound(value) {
    const raw = String(value ?? '')
      .trim()
      .toUpperCase();
    if (!raw || raw === 'ALL') return 'ALL';
    if (raw === 'OUT' || raw === '轮外') return 'OUT';
    const num = Number(raw);
    return Number.isInteger(num) && num >= 1 && num <= 30 ? String(num) : 'ALL';
  }

  function normalizeBoardPositions(raw) {
    const list = Array.isArray(raw) ? raw : String(raw ?? '').split(',');
    const chosen = new Set();
    for (const item of list) {
      const pos = String(item || '')
        .trim()
        .toUpperCase();
      if (pos === 'DST' || pos === 'D/ST') chosen.add('D/ST');
      else if (POS_ORDER.includes(pos)) chosen.add(pos);
    }
    const out = POS_ORDER.filter((p) => chosen.has(p));
    if (chosen.has('D/ST')) out.push('D/ST');
    return out;
  }

  function normText(value) {
    return rangeMod
      ? rangeMod.normalizeText(value)
      : String(value ?? '')
          .toLowerCase()
          .trim();
  }

  function validateReferenceDoc(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (doc.schema !== REFERENCE_SCHEMA && doc.mode !== 'archive_reference') return false;
    if (!Array.isArray(doc.rows)) return false;
    if (
      doc.state !== undefined &&
      !['preview', 'ok', 'approved', 'empty', 'error'].includes(doc.state)
    )
      return false;
    return true;
  }

  function posLabel(pos) {
    return pos === 'DST' || pos === 'D/ST' ? 'D/ST' : String(pos || '—');
  }

  /** 将存档行与当前图鉴/基础名单按 espnId 稳定键关联：保留存档 displayRank 与 archiveTeam，现队码另列。 */
  function enrichRows(doc, options = {}) {
    const atlasByEspn = options.atlasByEspn || {};
    const baseByEspn = options.baseByEspn || {};
    const byeMap = options.byeMap || {};
    const rawRows = Array.isArray(doc && doc.rows) ? doc.rows : [];
    const seen = new Set();
    const out = [];
    for (const raw of rawRows) {
      const espnId = String(raw && raw.espnId != null ? raw.espnId : '').trim();
      const rankNum = Number(raw && raw.displayRank);
      if (!espnId || seen.has(espnId)) continue;
      seen.add(espnId);
      const rank = Number.isInteger(rankNum) && rankNum >= 1 ? rankNum : null;
      const at = atlasByEspn[espnId] || null;
      const base = baseByEspn[espnId] || null;
      const name =
        String(raw.name || (at && at.name) || (base && base.name) || '').trim() || `球员 ${espnId}`;
      const position = String(
        raw.position || raw.archivePosition || (at && at.pos) || ''
      ).toUpperCase();
      const eligibleRaw = Array.isArray(raw.eligiblePositions) ? raw.eligiblePositions : [];
      const eligibleSet = new Set(
        [...eligibleRaw, position].map((p) => String(p || '').toUpperCase()).filter(Boolean)
      );
      if (position === 'DST' || position === 'D/ST') {
        eligibleSet.add('DST');
        eligibleSet.add('D/ST');
      }
      const archiveTeam = String(raw.archiveTeam || '')
        .trim()
        .toUpperCase();
      const currentTeam = String((at && at.team) || (base && base.team) || raw.team || '')
        .trim()
        .toUpperCase();
      const bye = Number.isFinite(byeMap[currentTeam])
        ? byeMap[currentTeam]
        : Number.isFinite(byeMap[archiveTeam])
          ? byeMap[archiveTeam]
          : at && Number.isFinite(at.bye)
            ? at.bye
            : null;
      const hasAtlas = Boolean(
        at &&
        at.hasAtlas !== false &&
        at.status !== 'base_only' &&
        at.status !== 'team_entity' &&
        at.id
      );
      const total =
        hasAtlas && typeof at.total === 'number' && Number.isFinite(at.total) ? at.total : null;
      out.push({
        espnId,
        playerKey: `espn:${espnId}`,
        gsisId: hasAtlas ? String(at.id) : '',
        displayRank: rank,
        name,
        position: position || '—',
        positionLabel: posLabel(position),
        eligiblePositions: [...eligibleSet],
        eligibilityLabel:
          [...eligibleSet]
            .filter((p) => p !== 'D/ST' && p !== 'DST')
            .map(posLabel)
            .join('/') || posLabel(position),
        archiveTeam: archiveTeam || '—',
        archivePosition: String(raw.archivePosition || position || '—'),
        currentTeam: currentTeam || '—',
        bye,
        total,
        hasAtlas,
        currentPosition: String((at && at.pos) || (base && base.pos) || '').toUpperCase(),
        archiveKey: String(raw.archiveKey || ''),
      });
    }
    out.sort((a, b) => (a.displayRank || 0) - (b.displayRank || 0));
    return out;
  }

  function matchesPosition(row, positions) {
    if (!positions.length) return true;
    return positions.some(
      (p) =>
        p === row.position ||
        (p === 'D/ST' && (row.position === 'DST' || row.position === 'D/ST')) ||
        row.eligiblePositions.includes(p)
    );
  }

  function rowWords(row, settings) {
    const ref = snakeMod
      ? snakeMod.roundAt(row.displayRank, settings.teams, settings.rounds)
      : null;
    return normText(
      [
        row.name,
        root.JFFLAtlasCenterList?.searchExtras?.(row.name, row.archiveTeam, row.currentTeam),
        row.archiveKey,
        row.position,
        row.positionLabel,
        row.archiveTeam,
        row.currentTeam,
        row.espnId,
        ref ? `r${ref} 第${ref}轮` : '轮外 out',
      ].join(' ')
    ).split(' ');
  }

  function matchesQuery(row, tokens, settings) {
    if (!tokens.length) return true;
    const words = rowWords(row, settings);
    return tokens.every((token) =>
      words.some((w) => w.startsWith(token) || (token.length >= 3 && w.includes(token)))
    );
  }

  function rangeStatusNotice(rankedTotal, range, rangeLimit) {
    if (range === 'all' || range === 500) {
      if (rankedTotal < BOARD_MAX_DISPLAY) {
        return {
          kind: 'insufficient_data',
          text: `数据不足：当前历史参考存档仅有 ${rankedTotal} 条有效排名，缺失顺位不补齐。`,
        };
      }
      return {
        kind: 'range_500',
        text: `前 500 范围：实际显示 ${Math.min(500, rankedTotal)} 条（榜内共 ${rankedTotal} 条有效排名）。`,
      };
    }
    if (rangeLimit === EXPECTED_ARCHIVE_COUNT && rankedTotal >= EXPECTED_ARCHIVE_COUNT) {
      return {
        kind: 'user_selected_400',
        text: `当前主动选择「前 400」范围，历史存档共 ${rankedTotal} 条有效排名。`,
      };
    }
    return {
      kind: 'range',
      text: `${rangeLabelFor(range)} 范围：截取原始名次 1–${rangeLimit}，未重新编号。`,
    };
  }

  function rangeLabelFor(range) {
    return range === 'all' ? '前 500（兼容全部上限）' : `前 ${range}`;
  }

  /**
   * 构建选秀参考榜视图：先按原始 displayRank 截取范围，再应用筛选与排序，永不重排 displayRank。
   * K 与签位标记均以原始 displayRank 计算。
   */
  function buildBoardView(rows, state = {}) {
    const settings = snakeMod
      ? snakeMod.normalizeSnakeSettings(state.snake)
      : { teams: 16, rounds: 21 };
    const range = normalizeBoardRange(state.range);
    const rangeLimit = range === 'all' ? BOARD_MAX_DISPLAY : range;
    const positions = normalizeBoardPositions(state.positions);
    const team = String(state.team || 'ALL')
      .trim()
      .toUpperCase();
    const refRound = normalizeBoardRefRound(state.refRound);
    const byeWeek =
      Number.isInteger(Number(state.byeWeek)) && Number(state.byeWeek) > 0
        ? Number(state.byeWeek)
        : null;
    const followOnly = Boolean(state.followOnly);
    const followSet = new Set(Array.isArray(state.followKeys) ? state.followKeys : []);
    const tokens = normText(state.query).split(' ').filter(Boolean);

    const all = Array.isArray(rows) ? rows : [];
    const ranked = all
      .filter((r) => Number.isInteger(r.displayRank) && r.displayRank >= 1)
      .sort((a, b) => a.displayRank - b.displayRank || a.espnId.localeCompare(b.espnId));
    const unrankedTotal = all.length - ranked.length;
    const inRangeIds = new Set(
      ranked.filter((r) => r.displayRank <= rangeLimit).map((r) => r.espnId)
    );
    const queryActive = tokens.length > 0;
    // 与官网核心检索口径一致：输入搜索词时在存档全榜内检索，范围外命中明确标注「范围外」，不拼入非存档成员
    const pool = queryActive
      ? ranked.filter((r) => r.displayRank <= BOARD_MAX_DISPLAY)
      : ranked.filter((r) => r.displayRank <= rangeLimit);

    const filtered = pool.filter((row) => {
      if (team !== 'ALL' && row.currentTeam !== team && row.archiveTeam !== team) return false;
      if (!matchesPosition(row, positions)) return false;
      if (queryActive && !matchesQuery(row, tokens, settings)) return false;
      const ref = snakeMod
        ? snakeMod.roundAt(row.displayRank, settings.teams, settings.rounds)
        : null;
      if (refRound === 'OUT' && ref !== null) return false;
      if (refRound !== 'ALL' && refRound !== 'OUT' && ref !== Number(refRound)) return false;
      if (byeWeek !== null && row.bye === byeWeek) return false;
      if (followOnly && !followSet.has(row.playerKey)) return false;
      return true;
    });

    const sortKey = state.sortKey === 'total' ? 'total' : 'rank';
    const sortDir = state.sortDir === 'desc' ? 'desc' : 'asc';
    const prepared = filtered.map((row) => {
      const ref = snakeMod
        ? snakeMod.roundAt(row.displayRank, settings.teams, settings.rounds)
        : null;
      return {
        ...row,
        refRound: ref,
        refRoundLabel: ref === null ? '轮外' : `R${ref}`,
        inRange: inRangeIds.has(row.espnId),
        outOfRangeLabel: queryActive && !inRangeIds.has(row.espnId) ? '范围外' : '',
      };
    });

    prepared.sort((a, b) => {
      if (sortKey === 'total') {
        const va = a.total === null ? (sortDir === 'desc' ? -Infinity : Infinity) : a.total;
        const vb = b.total === null ? (sortDir === 'desc' ? -Infinity : Infinity) : b.total;
        if (va !== vb) return sortDir === 'desc' ? vb - va : va - vb;
        return a.displayRank - b.displayRank || a.espnId.localeCompare(b.espnId);
      }
      if (a.displayRank !== b.displayRank) {
        return sortDir === 'desc' ? b.displayRank - a.displayRank : a.displayRank - b.displayRank;
      }
      return a.espnId.localeCompare(b.espnId);
    });

    return {
      rows: prepared,
      rankedTotal: ranked.length,
      unrankedTotal,
      range,
      rangeLimit,
      rangeLabel: rangeLabelFor(range),
      rangeNotice: rangeStatusNotice(ranked.length, range, rangeLimit),
      queryActive,
      positions,
      team,
      refRound,
      byeWeek,
      followOnly,
      sortKey,
      sortDir,
    };
  }

  function renderRailAndSettings(model) {
    const s = model.snake;
    const open = model.settingsOpen !== false;
    const summaryText = `${open ? '收起' : '展开'}选秀设置 · ${s.teams}队 · 第${s.slot}顺位 · ${s.rounds}轮`;
    const teamsInput = `<label class="center-board-field"><span>联盟人数（6–18队）</span><input type="number" class="atlas-input" data-board-snake="teams" min="6" max="18" step="1" value="${s.teams}" aria-label="联盟人数" /></label>`;
    const slotOptions = [];
    for (let i = 1; i <= s.teams; i += 1) {
      slotOptions.push(
        `<option value="${i}"${i === s.slot ? ' selected' : ''}>第 ${i} 顺位</option>`
      );
    }
    const slotInput = `<label class="center-board-field"><span>个人顺位（1–${s.teams}）</span><select class="atlas-select" data-board-snake="slot" aria-label="个人顺位">${slotOptions.join('')}</select></label>`;
    const roundsInput = `<label class="center-board-field"><span>选秀轮次（1–30轮）</span><input type="number" class="atlas-input" data-board-snake="rounds" min="1" max="30" step="1" value="${s.rounds}" aria-label="选秀轮次" /></label>`;
    const errorHtml = model.snakeError
      ? `<p class="center-snake-error" data-board-settings-error="true" role="alert">${esc(model.snakeError)}</p>`
      : '';
    const settingsHtml =
      `<details class="center-board-settings" data-board-settings="true"${open ? ' open' : ''}>` +
      `<summary data-board-action="toggle-settings"><span data-settings-summary="true">${esc(summaryText)}</span></summary>` +
      `<div class="center-board-settings-body"><div class="center-board-settings-grid">${teamsInput}${slotInput}${roundsInput}</div>` +
      errorHtml +
      '</div></details>';

    const rail = model.rail;
    const railButtons = rail.buttons
      .map(
        (b) =>
          `<button type="button" class="center-pick-btn${b.selected ? ' is-selected' : ''}" data-board-action="jump-pick" data-board-round="${b.round}" data-board-pick="${b.pick}" title="第 ${b.round} 轮 · 总第 ${b.pick} 签${b.disabled ? '（' + esc(b.reason) + '）' : ''}" aria-pressed="${b.selected ? 'true' : 'false'}"${b.disabled ? ' disabled' : ''}><small>R${b.round}</small> #${b.pick}</button>`
      )
      .join('');
    const railHtml =
      '<div class="center-pick-rail-wrap" data-pick-rail-wrap="true">' +
      `<div class="center-pick-rail-head"><span>我的个人签位（${s.teams} 队 · 第 ${s.slot} 顺位 · ${s.rounds} 轮）· 点击跳转定位，可横向拖动</span>` +
      `<button type="button" class="button ghost center-rail-toggle" data-board-action="toggle-settings">${open ? '收起选秀设置' : '展开选秀设置'}</button></div>` +
      '<div class="center-pick-rail-scroll"><button type="button" class="center-rail-nav" data-board-action="rail-prev" aria-label="向左滚动签位条">←</button>' +
      `<div class="center-pick-rail" id="center-pick-rail" role="group" aria-label="个人签位横向列表">${railButtons}</div>` +
      '<button type="button" class="center-rail-nav" data-board-action="rail-next" aria-label="向右滚动签位条">→</button></div>' +
      '</div>';

    const noticeHtml = model.boardNotice
      ? `<div class="center-board-notice" data-board-notice="true" role="status"><span>${esc(model.boardNotice)}</span>${model.conflictAction ? ` <button type="button" class="button ghost" data-board-action="${esc(model.conflictAction.action)}"${model.conflictAction.round ? ` data-board-round="${model.conflictAction.round}"` : ''}>${esc(model.conflictAction.label)}</button>` : ''}</div>`
      : '';
    return settingsHtml + railHtml + noticeHtml;
  }

  function renderBoardDetail(model) {
    const row = model.detailRow;
    if (!row) return '';
    const followList = Array.isArray(model.followList) ? model.followList : [];
    const compareList = Array.isArray(model.compareList) ? model.compareList : [];
    const followed = followList.includes(row.playerKey);
    const compared = compareList.includes(row.playerKey);
    const hasAtlasLink = Boolean(row.hasAtlas && row.gsisId);
    const link = hasAtlasLink
      ? `<p class="center-base-detail-atlas"><a class="center-player-link" data-center-action="player" data-center-player-id="${esc(row.gsisId)}" href="./?league=${encodeURIComponent(model.league || '')}&player=${encodeURIComponent(row.gsisId)}">打开完整球员图鉴</a></p>`
      : '<p class="center-base-detail-noatlas" data-base-detail="no-atlas">暂无球员图鉴（显示基础摘要，不发起图鉴请求，原参考名次保留）</p>';
    const cmpNotice = model.compareNotice
      ? `<p class="center-base-detail-notice" data-compare-notice-summary="true" role="status">${esc(model.compareNotice)}</p>`
      : '';
    return (
      '<div class="center-board-detail-outer" data-board-detail-card="true"><div class="center-base-detail-card">' +
      `<div class="center-base-detail-head"><h3>${esc(row.name)}（参考名次 K=${row.displayRank}）</h3>` +
      '<button type="button" class="button ghost" data-board-action="close-detail">关闭摘要</button></div>' +
      link +
      `<dl class="center-base-detail-fields"><div><dt>位置 / 资格</dt><dd>${esc(row.positionLabel)} · 资格 ${esc(row.eligibilityLabel)}</dd></div>` +
      `<div><dt>存档队码（12/20 存档）</dt><dd>${esc(row.archiveTeam)}（存档原位置 ${esc(row.archivePosition)}）</dd></div>` +
      `<div><dt>当前球队</dt><dd>${esc(row.currentTeam)}</dd></div>` +
      `<div><dt>参考轮次</dt><dd>${esc(row.refRoundLabel)}</dd></div>` +
      `<div><dt>赛季总分（当前联盟辅助值）</dt><dd>${row.total === null ? '—' : esc(String(Math.round(row.total * 100) / 100))}</dd></div>` +
      `<div><dt>ESPN ID</dt><dd>${esc(row.espnId)}</dd></div></dl>` +
      '<div class="center-base-detail-actions">' +
      `<button type="button" class="atlas-sub-pill" data-center-action="toggle-follow" data-base-key="${esc(row.playerKey)}" data-name="${esc(row.name)}" data-pos="${esc(row.position)}" aria-pressed="${followed ? 'true' : 'false'}">${followed ? '取消关注' : '关注'}</button>` +
      `<button type="button" class="atlas-sub-pill" data-center-action="toggle-compare" data-base-key="${esc(row.playerKey)}" data-name="${esc(row.name)}" data-pos="${esc(row.position)}" aria-pressed="${compared ? 'true' : 'false'}">${compared ? '移出对比' : '加入对比'}</button>` +
      '</div>' +
      cmpNotice +
      `<p class="center-base-detail-lists" data-board-compare-state="${compared ? 'in' : 'out'}">${compared ? '已在对比候选中' : '未加入对比'} · 对比候选 ${compareList.length}/4 人</p>` +
      '<p class="center-source-note">历史参考名次来自 2026 历史存档及补充排名，不代表真实选秀顺位。</p>' +
      '</div></div>'
    );
  }

  function renderGatesBlock(doc) {
    const gates = doc && doc.gates;
    if (!gates || typeof gates !== 'object' || Object.keys(gates).length === 0) return '';
    const items = ['G1', 'G2', 'G3', 'G4']
      .map((key) => {
        const g = gates[key] && typeof gates[key] === 'object' ? gates[key] : null;
        if (g && (g.status === 'pass' || g.status === 'fail')) {
          const st = g.status;
          return `<li data-gate="${key}" data-gate-status="${st}"><b>${key} ${st === 'pass' ? '通过' : '未通过'}</b>：${esc(g.reason || '')}</li>`;
        }
        const reason = g && g.reason ? esc(g.reason) : '缺少该门禁检查记录';
        return `<li data-gate="${key}" data-gate-status="unchecked"><b>${key} 未检查</b>：${reason}</li>`;
      })
      .join('');
    return `<ul class="center-board-gates" data-board-gates="true">${items}</ul>`;
  }

  function renderReferenceDetails(doc) {
    const d = doc && typeof doc === 'object' ? doc : null;
    if (!d) {
      return (
        '<ul class="center-source-list"><li><b>2026 选秀历史参考榜（archive_reference）</b>' +
        '<span>数据尚未载入。</span></li></ul>'
      );
    }
    const rows = Array.isArray(d.rows) ? d.rows : [];
    const showExtensionNote = rows.some((r) => Number(r && r.displayRank) > 400);
    const approval = d.approval && typeof d.approval === 'object' ? d.approval : null;
    const parts = [
      '<ul class="center-source-list"><li><b>2026 选秀历史参考榜（archive_reference）</b>',
      `<span>来源：${esc(d.source || '—')}</span>`,
      '<span>定位：历史存档及补充排名，仅供选秀分析参考、选秀功能测试及获准范围内展示；不是 2026-08-25 真实选秀日快照，不代表 ESPN 官方发布的完整 500 人榜。</span>',
      `<span>冻结日：${esc(d.archiveDate || '—')}（交付包冻结日，非选秀日核验时点）</span>`,
      `<span>版本与指纹：${esc(d.dataVersion || '—')} · SHA-256 ${esc(String(d.sha256 || '').slice(0, 16))}… · 当前可用 ${esc(String(d.availableCount ?? rows.length))}/${esc(String(d.expectedCount ?? '—'))} 人</span>`,
      '<span>排名形成方式：前 400 名沿用 V1.3.2 历史存档；401–500 名按 2026-12-27 ESPN STANDARD 排序扩展（如有）；严格按原始 displayRank 展示，不以得分、ADP 或真实成交顺位替代；展示序号不等于原始排名。</span>',
      '</li></ul>',
    ];
    if (showExtensionNote) {
      parts.push(
        '<p class="center-source-note" data-extension-note="true">前400名沿用历史存档，401–500名按2026年12月27日 ESPN STANDARD 排序扩展。展示序号不等于原始排名。</p>'
      );
    }
    const notes = [];
    if (approval) {
      const approvedFields = Array.isArray(approval.approvedFields) ? approval.approvedFields : [];
      const derivedFields = Array.isArray(approval.approvedDerivedFields)
        ? approval.approvedDerivedFields
        : [];
      const envs = Array.isArray(approval.allowedEnvironments) ? approval.allowedEnvironments : [];
      const isPublicApproval =
        approval.approvedUsage === 'public_historical_reference' &&
        approval.publicDisplayAllowed === true;
      const usageLine = isPublicApproval
        ? `<li data-approval-field="approvedUsage">批准用途：${esc(approval.approvedUsage || '—')} · 已获准公开展示；不代表 ESPN 官方发布</li>`
        : `<li data-approval-field="approvedUsage">批准用途：${esc(approval.approvedUsage || '—')} · 仅限内部测试与受控验收；非外部公开再发布授权</li>`;
      const basisLine = isPublicApproval
        ? `<li data-approval-field="approvalBasis">批准依据：${esc(approval.approvalBasis || '—')}</li>`
        : '';
      notes.push(
        `<div class="center-source-note" data-source="approval"${isPublicApproval ? ' data-approval-public="true"' : ''}><p><b>${isPublicApproval ? '2026 历史参考榜正式公开展示批准记录' : '2026 历史参考榜批次批准记录'}</b></p><ul>` +
          `<li data-approval-field="approvalId">批准编号：${esc(approval.approvalId || '—')}（${esc(approval.status || '—')}）</li>` +
          usageLine +
          basisLine +
          `<li data-approval-field="scope">批准范围：season ${esc(String(approval.season ?? '—'))} · ${esc(approval.dataType || 'historical_reference')} · ${esc(approval.dataVersion || '—')} · SHA-256 ${esc(approval.sha256 || '')}</li>` +
          `<li data-approval-field="allowedFields">允许字段：${esc(approvedFields.join(', ') || '—')}${derivedFields.length ? `；派生展示：${esc(derivedFields.join(', '))}` : ''}</li>` +
          `<li data-approval-field="validity">适用环境：${esc(envs.join(', ') || '—')} · 批准人：${esc(approval.approvedBy || '—')} · 批准日期：${esc(approval.approvedAt || '—')} · 有效期至：${esc(approval.expiresAt || '—')}</li>` +
          `<li>原始 ESPN published 标记保持真实值；${isPublicApproval ? '项目正式公开展示批准不等同于 ESPN 官方发布记录' : '内部审批不等同于 ESPN 官方发布记录'}，不改变 draftDayVerified=false。</li>` +
          '</ul></div>'
      );
    }
    notes.push(
      '<div class="center-source-note" data-source="gates"><p>原始 G1–G4 发布门禁审核状态（保留）：</p>' +
        renderGatesBlock(d)
    );
    const missing = gatesMissing(d);
    if (missing.length && !['preview', 'ok', 'approved'].includes(d.state)) {
      notes.push(
        `<div class="center-source-note"><p>正式展示仍需补充的最小证据：</p><ul>${missing
          .map((m) => `<li>${esc(m)}</li>`)
          .join('')}</ul></div>`
      );
    }
    notes.push('</div>');
    notes.push(
      '<p class="center-source-note" data-source="status">区分三种数据口径：archive_reference（2026 历史参考榜）· 2026 实际选秀复盘（recap）· 2027 正式快照（snapshot），三者相互独立；2026 历史参考榜批准仅适用于本榜单，不适用于 2027 正式快照。</p>'
    );
    return parts.join('') + notes.join('');
  }

  function renderBoardPanel(model) {
    const doc = model.doc || {};
    const stateValid = ['preview', 'ok', 'approved'].includes(doc.state);
    const head =
      '<div class="center-board-head" data-board-mode="archive_reference">' +
      '<h2>2026 选秀历史参考榜</h2>' +
      '<p class="center-board-source" data-board-source-text="true">历史存档及补充排名，非选秀日核验快照，非ADP。</p>' +
      '</div>';

    if (model.status === 'loading' || model.status === 'idle') {
      return (
        head +
        '<p class="center-recap-empty" data-board-state="loading">正在读取 2026 选秀历史参考榜…</p>'
      );
    }
    if (model.status === 'error') {
      return (
        head +
        `<p class="center-recap-empty" data-board-state="error">2026 选秀历史参考榜读取失败：${esc(model.error && model.error.message ? model.error.message : '未知错误')}</p>` +
        '<button type="button" class="button ghost" data-board-action="retry">重试参考榜</button>'
      );
    }
    const isPreview = doc.state === 'preview' && doc.previewOnly === true;
    const isApproved = doc.state === 'approved';
    if (!stateValid) {
      const reason = doc.reason || 'reference_unavailable';
      const visibleText =
        reason === 'reference_publish_blocked'
          ? '2026 选秀历史参考榜暂未开放展示。'
          : reason === 'reference_approval_expired'
            ? '2026 选秀历史参考榜临时批准已到期，等待重新审核。'
            : reason === 'reference_not_provided'
              ? '2026 选秀历史参考榜数据暂未提供。'
              : `2026 选秀历史参考榜当前不可用（${reason}）。`;
      return (
        head +
        `<div class="center-board-empty" data-board-state="empty" data-board-reason="${esc(reason)}">` +
        `<p><strong>${esc(visibleText)}</strong></p>` +
        '<p class="center-source-note">数据来源、排名形成方式与审核状态见「数据来源、覆盖时间与资料状态说明」。</p>' +
        '<div class="center-board-empty-actions">' +
        '<button type="button" class="button ghost" data-board-action="goto-scope" data-board-scope="recap">查看 2026 真实选秀复盘</button>' +
        '<button type="button" class="button ghost" data-board-action="goto-scope" data-board-scope="rank">查看 2027 正式快照</button>' +
        '</div></div>'
      );
    }

    const view = model.view;
    const visible = model.visibleRows || [];
    const markers = model.markers || { byIndex: new Map(), exactRanks: new Set(), active: false };
    const followList = model.followList || [];
    const compareList = model.compareList || [];
    const compareOpen = Boolean(model.compareOpen);
    const s = model.snake;
    const rangePills = BOARD_RANGES.map((opt) => {
      const label =
        opt === 500 && view.rankedTotal < BOARD_MAX_DISPLAY
          ? `前 500（仅 ${view.rankedTotal} 条）`
          : `前 ${opt}`;
      return `<button type="button" class="atlas-sub-pill center-range-pill" data-board-action="board-range" data-board-range="${opt}" aria-pressed="${String(view.range) === String(opt)}">${label}</button>`;
    }).join('');

    const refOptions = [
      `<option value="ALL"${view.refRound === 'ALL' ? ' selected' : ''}>全部参考轮次</option>`,
    ];
    for (let r = 1; r <= s.rounds; r += 1) {
      refOptions.push(
        `<option value="${r}"${view.refRound === String(r) ? ' selected' : ''}>参考 R${r}（第 ${(r - 1) * s.teams + 1}–${r * s.teams} 名）</option>`
      );
    }
    refOptions.push(
      `<option value="OUT"${view.refRound === 'OUT' ? ' selected' : ''}>轮外（超过 ${s.rounds} 轮）</option>`
    );

    const byeOptions = [
      `<option value=""${!view.byeWeek ? ' selected' : ''}>全部球队（不限轮空）</option>`,
    ];
    for (const w of model.byeWeekOptions || []) {
      byeOptions.push(
        `<option value="${w}"${view.byeWeek === w ? ' selected' : ''}>排除第 ${w} 周轮空球队</option>`
      );
    }

    const extraBar =
      '<div class="center-board-filterbar">' +
      `<div class="center-range-pills" role="group" aria-label="展示排名范围">${rangePills}</div>` +
      `<label class="center-board-inline-filter"><span>参考轮次</span><select class="atlas-select" data-board-filter="refRound">${refOptions.join('')}</select></label>` +
      `<label class="center-board-inline-filter"><span>轮空筛选</span><select class="atlas-select" data-board-filter="byeWeek">${byeOptions.join('')}</select></label>` +
      `<button type="button" class="atlas-sub-pill center-follow-pill" data-board-action="follow-only" aria-pressed="${view.followOnly ? 'true' : 'false'}">${view.followOnly ? '已开启：只看关注' : '只看关注'}</button>` +
      (view.positions.length ||
      view.queryActive ||
      view.team !== 'ALL' ||
      view.refRound !== 'ALL' ||
      view.byeWeek ||
      view.followOnly
        ? '<button type="button" class="button ghost" data-board-action="clear-board-filters">清除榜单筛选</button>'
        : '') +
      '</div>';

    // WB-07：仅在显式传入非 general 的 dynamicView 时切换动态列；默认综合信息保持原 8 列 HTML 不变。
    const dyn =
      model.dynamicView && model.dynamicView.id && model.dynamicView.id !== 'general'
        ? model.dynamicView
        : null;
    const dynCols = dyn && Array.isArray(dyn.columns) ? dyn.columns : [];
    const sortNotice =
      markers.active === false
        ? dyn && view.sortKey !== 'total'
          ? `<div class="center-board-sort-notice" data-board-sort-notice="total"><span>当前按非参考榜顺序（${esc(view.sortKey)}）排列，个人签位红线已隐藏；原始名次 K 保留不变。</span> <button type="button" class="button ghost" data-board-action="restore-rank">恢复参考排名排序</button></div>`
          : `<div class="center-board-sort-notice" data-board-sort-notice="total"><span>当前按赛季总分${view.sortDir === 'desc' ? '降序' : '升序'}排列，个人签位红线已隐藏；原始名次 K 保留不变。</span> <button type="button" class="button ghost" data-board-action="restore-rank">恢复参考排名排序</button></div>`
        : view.sortDir === 'desc' && view.sortKey === 'rank'
          ? '<p class="center-source-note" data-board-dir-note="desc">当前为参考名次 K 倒序展示，红线仍按原始名次 K 定位并显示在该签应处位置。</p>'
          : '';

    const arrowRank = view.sortKey === 'rank' ? (view.sortDir === 'desc' ? '↓' : '↑') : '↕';
    const arrowTotal = view.sortKey === 'total' ? (view.sortDir === 'desc' ? '↓' : '↑') : '↕';
    const baseCols = dyn
      ? ['参考名次 K', '球员', '位置/资格', ...dynCols.map((c) => c.label), '详情']
      : ['参考名次 K', '球员', '位置/资格', '存档队码', '现队码', '参考轮次', '赛季总分', '操作'];
    const colCount = baseCols.length + (compareOpen ? 1 : 0);
    const dynHeadCells = dynCols
      .map((c) => {
        if (!c.sortable) {
          return `<th scope="col" class="c-field is-gated" data-field-col="${esc(c.id)}" aria-sort="none"><button type="button" class="center-sort" disabled title="${esc(c.reason || '榜单字段未授权，排序已禁用')}">${esc(c.label)}</button></th>`;
        }
        const active = view.sortKey === c.sortKey;
        const arrow = active ? (view.sortDir === 'desc' ? '↓' : '↑') : '↕';
        const ariaSort = active ? (view.sortDir === 'desc' ? 'descending' : 'ascending') : 'none';
        if (c.sortKey === 'total') {
          return `<th scope="col" class="c-field" data-field-col="${esc(c.id)}" aria-sort="${ariaSort}"><button type="button" class="center-sort" data-board-action="sort" data-board-sort="total" aria-label="按${esc(c.label)}排序">${esc(c.label)} <span class="center-arrow">${arrow}</span></button></th>`;
        }
        return `<th scope="col" class="c-field" data-field-col="${esc(c.id)}" aria-sort="${ariaSort}"><button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${esc(c.sortKey)}" aria-label="按${esc(c.label)}排序">${esc(c.label)} <span class="center-arrow">${arrow}</span></button></th>`;
      })
      .join('');
    const headHtml = dyn
      ? '<thead><tr>' +
        (compareOpen ? '<th scope="col">对比</th>' : '') +
        `<th scope="col" class="c-rank" aria-sort="${view.sortKey === 'rank' ? (view.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'}"><button type="button" class="center-sort" data-board-action="sort" data-board-sort="rank">参考名次 K <span class="center-arrow">${arrowRank}</span></button></th>` +
        '<th scope="col" class="c-name">球员</th><th scope="col">位置/资格</th>' +
        dynHeadCells +
        '<th scope="col">详情</th></tr></thead>'
      : '<thead><tr>' +
        (compareOpen ? '<th scope="col">对比</th>' : '') +
        `<th scope="col" aria-sort="${view.sortKey === 'rank' ? (view.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'}"><button type="button" class="center-sort" data-board-action="sort" data-board-sort="rank">参考名次 K <span class="center-arrow">${arrowRank}</span></button></th>` +
        '<th scope="col" class="c-name">球员</th><th scope="col">位置/资格</th><th scope="col">存档队码</th><th scope="col">现队码</th><th scope="col">参考轮次</th>' +
        `<th scope="col" aria-sort="${view.sortKey === 'total' ? (view.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'}"><button type="button" class="center-sort" data-board-action="sort" data-board-sort="total">赛季总分 <span class="center-arrow">${arrowTotal}</span></button></th>` +
        '<th scope="col">详情</th></tr></thead>';

    const lineHtml = (m) => {
      const focused = model.focusedRound === m.round ? ' is-focused' : '';
      return `<tr class="center-board-pick-line myPick${m.exact ? '' : ' is-filtered-out'}${focused}" id="${esc(m.id)}" data-pick="${m.pick}" data-board-round="${m.round}" data-exact="${m.exact ? 'true' : 'false'}"><td colspan="${colCount}"><div class="center-board-pick-line-inner"><b>${esc(m.label)}</b>${m.note ? `<i>${esc(m.note)}</i>` : ''}</div></td></tr>`;
    };
    const rowHtml = (row, idx) => {
      const isExactTarget = markers.exactRanks && markers.exactRanks.has(row.displayRank);
      const nearFocus =
        model.focusedPick != null && Math.abs(row.displayRank - model.focusedPick) <= 1;
      const cls = `center-row center-board-row${isExactTarget ? ' center-board-row-target' : ''}${nearFocus ? ' is-board-context' : ''}${row.outOfRangeLabel ? ' is-out-of-range' : ''}`;
      const followed = followList.includes(row.playerKey);
      const compared = compareList.includes(row.playerKey);
      const posText =
        row.eligibilityLabel && row.eligibilityLabel !== row.positionLabel
          ? `${row.positionLabel}（资格 ${row.eligibilityLabel}）`
          : row.positionLabel;
      const flag = row.outOfRangeLabel
        ? `<span class="center-range-flag">${esc(row.outOfRangeLabel)}</span>`
        : !row.hasAtlas
          ? '<span class="center-range-flag" data-no-atlas-badge="true">无图鉴</span>'
          : '';
      let cells = compareOpen
        ? `<td class="c-compare"><input type="checkbox" class="center-row-check" data-center-action="compare-check" data-base-key="${esc(row.playerKey)}" data-name="${esc(row.name)}" data-pos="${esc(row.position)}" aria-label="将${esc(row.name)}加入对比" ${compared ? 'checked' : ''} /></td>`
        : '';
      cells += `<td class="c-rank" data-k="${row.displayRank}">${row.displayRank}</td>`;
      cells += `<td class="c-name"><div class="center-player-cell"><button type="button" class="center-follow-btn" data-center-action="toggle-follow" data-base-key="${esc(row.playerKey)}" data-name="${esc(row.name)}" data-pos="${esc(row.position)}" aria-pressed="${followed ? 'true' : 'false'}" title="${followed ? '取消关注' : '关注'}">${followed ? '★' : '☆'}</button><button type="button" class="center-board-name-btn" data-board-action="detail" data-board-key="${esc(row.espnId)}">${esc(row.name)}</button>${flag}</div></td>`;
      if (dyn) {
        cells += `<td class="c-pos">${esc(posText)}</td>`;
        const rowMap =
          dyn.cellsByKey && dyn.cellsByKey[row.espnId] ? dyn.cellsByKey[row.espnId] : {};
        for (const col of dynCols) {
          const info = rowMap[col.id] || { text: '—', value: null };
          const valAttr =
            info.value === null || info.value === undefined
              ? ''
              : ` data-value="${esc(String(info.value))}"`;
          const titleAttr = info.hint ? ` title="${esc(info.hint)}"` : '';
          cells += `<td class="c-field c-field-${esc(col.id)}" data-field-id="${esc(col.id)}" data-label="${esc(col.label)}"${valAttr}${titleAttr}>${esc(info.text)}</td>`;
        }
        cells += `<td><button type="button" class="button ghost center-board-detail-btn" data-board-action="detail" data-board-key="${esc(row.espnId)}">摘要</button></td>`;
        return `<tr class="${cls}" data-board-row-id="${esc(row.espnId)}" data-display-rank="${row.displayRank}" data-row-index="${idx}">${cells}</tr>`;
      }
      cells += `<td>${esc(posText)}</td><td data-archive-team="${esc(row.archiveTeam)}">${esc(row.archiveTeam)}</td><td data-current-team="${esc(row.currentTeam)}">${esc(row.currentTeam)}</td><td data-ref-round="${row.refRound === null ? 'OUT' : row.refRound}">${esc(row.refRoundLabel)}</td>`;
      cells += `<td>${row.total === null ? '—' : esc(String(Math.round(row.total * 100) / 100))}</td>`;
      cells += `<td><button type="button" class="button ghost center-board-detail-btn" data-board-action="detail" data-board-key="${esc(row.espnId)}">摘要</button></td>`;
      return `<tr class="${cls}" data-board-row-id="${esc(row.espnId)}" data-display-rank="${row.displayRank}" data-row-index="${idx}">${cells}</tr>`;
    };

    let bodyHtml = '';
    for (let i = 0; i <= visible.length; i += 1) {
      if (markers.byIndex && markers.byIndex.has(i)) {
        for (const m of markers.byIndex.get(i)) bodyHtml += lineHtml(m);
      }
      if (i < visible.length) bodyHtml += rowHtml(visible[i], i);
    }
    if (!bodyHtml) {
      bodyHtml = `<tr><td colspan="${colCount}" class="empty-state center-empty" data-board-empty-filter="true">当前筛选条件下无参考榜球员（不绘制虚假签位线）。<button type="button" class="button ghost" data-board-action="clear-board-filters">清除榜单筛选</button></td></tr>`;
    }

    const detailBlock = model.detailRow ? renderBoardDetail(model) : '';
    const summary =
      `2026 选秀历史参考榜共 ${view.rankedTotal} 条（未排名 ${view.unrankedTotal} 条不计入），${esc(view.rangeLabel)}范围内 ${Math.min(view.rangeLimit, view.rankedTotal)} 条` +
      ` · 筛选后命中 ${view.rows.length} 人（当前渲染 ${visible.length} 人）` +
      (view.positions.length ? ` · 位置 ${esc(view.positions.join('/'))}` : '') +
      (view.refRound !== 'ALL'
        ? ` · 参考轮次筛选 ${view.refRound === 'OUT' ? '轮外' : `R${view.refRound}`}`
        : '') +
      (view.followOnly ? ' · 仅关注' : '');

    const bannerHtml = isApproved
      ? `<div class="center-board-preview-banner" data-preview-banner="approved" data-approval-only="true"><b>2026 选秀历史参考榜</b> · 项目内部批准版本（仅限内部测试与受控验收）· 已加载 ${esc(String(doc.availableCount ?? view.rankedTotal))} 人。${doc.completeNotice ? esc(doc.completeNotice) : ''}</div>`
      : isPreview
        ? `<div class="center-board-preview-banner" data-preview-banner="true" data-preview-only="true"><b>本地隔离预览（未正式发布）</b> · 已加载 ${esc(String(doc.availableCount ?? view.rankedTotal))} 人历史参考排名。${doc.completeNotice ? esc(doc.completeNotice) : ''}</div>`
        : `<div class="center-board-preview-banner" data-preview-banner="false"><b>2026 选秀历史参考榜</b> · 已加载 ${esc(String(doc.availableCount ?? view.rankedTotal))} 人。</div>`;

    return (
      head +
      bannerHtml +
      extraBar +
      `<p class="center-board-range-note" data-board-range-note="${esc(view.rangeNotice.kind)}" data-range="${esc(String(view.range))}">${esc(view.rangeNotice.text)}</p>` +
      `<p class="center-recap-time" data-board-summary="true">${summary}</p>` +
      sortNotice +
      `<div class="center-table-wrap center-board-wrap" data-board-wrap="true" data-total-rows="${view.rows.length}" data-rendered-rows="${visible.length}"><table class="center-table center-board-table" data-board-table="1" data-board-view="${esc(dyn ? dyn.id : 'general')}" aria-label="2026 选秀历史参考榜">${headHtml}<tbody>${bodyHtml}</tbody></table></div>` +
      detailBlock +
      (visible.length < view.rows.length
        ? `<p class="center-recap-search-note" data-progressive-more="true">已渐进渲染前 ${visible.length} / ${view.rows.length} 行；向下滚动自动加载更多，点击签位跳转自动展开至目标位置。</p>`
        : '') +
      '<p class="center-source-note" data-board-footer-note="true">红色虚线为个人签位（我的第 R 轮 · 总第 P 签）；历史参考排名仅作选秀分析参考，不代表真实选秀顺位。详细来源、排名形成方式及审核状态见「数据来源、覆盖时间与资料状态说明」。</p>'
    );
  }

  function gatesMissing(doc) {
    return Array.isArray(doc.gates?.missingEvidence) ? doc.gates.missingEvidence : [];
  }

  function createBoardStore(options = {}) {
    const baseUrl = options.url || REFERENCE_URL;
    const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : 10000;
    const fetchImpl =
      typeof options.fetchImpl === 'function'
        ? options.fetchImpl
        : typeof root.fetch === 'function'
          ? root.fetch.bind(root)
          : null;
    let controller = null;
    async function load(params = {}) {
      if (!fetchImpl) throw new Error('当前环境不支持 fetch');
      if (controller && typeof controller.abort === 'function') controller.abort();
      const Ctor =
        typeof root.AbortController === 'function'
          ? root.AbortController
          : typeof AbortController === 'function'
            ? AbortController
            : null;
      controller = Ctor ? new Ctor() : null;
      const url = params.season
        ? `${baseUrl}?season=${encodeURIComponent(String(params.season))}`
        : baseUrl;
      const timer = setTimeout(() => {
        if (controller && typeof controller.abort === 'function') controller.abort();
      }, timeoutMs);
      try {
        const resp = await fetchImpl(url, {
          cache: 'no-cache',
          signal: controller ? controller.signal : undefined,
        });
        if (!resp || !resp.ok)
          throw new Error(`参考榜接口请求失败（HTTP ${resp ? resp.status : '—'}）`);
        const doc =
          typeof resp.text === 'function' ? JSON.parse(await resp.text()) : await resp.json();
        if (!validateReferenceDoc(doc)) throw new Error('历史参考榜返回结构不符合约定');
        return doc;
      } finally {
        clearTimeout(timer);
      }
    }
    function cancel() {
      if (controller && typeof controller.abort === 'function') controller.abort();
      controller = null;
    }
    return { load, cancel };
  }

  const api = {
    SCOPE_BOARD,
    REFERENCE_URL,
    REFERENCE_SCHEMA,
    BOARD_RANGES,
    BOARD_DEFAULT_RANGE,
    BOARD_MAX_DISPLAY,
    BOARD_PAGE,
    BOARD_POS_FILTERS,
    normalizeBoardRange,
    normalizeBoardRefRound,
    normalizeBoardPositions,
    validateReferenceDoc,
    enrichRows,
    buildBoardView,
    renderRailAndSettings,
    renderGatesBlock,
    renderReferenceDetails,
    renderBoardPanel,
    createBoardStore,
  };
  root.JFFLAtlasCenterBoard = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
