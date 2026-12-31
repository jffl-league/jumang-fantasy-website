/* JFFL Player Data Center · 2026 选秀复盘、2027 快照与无图鉴基础摘要。 */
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

  const rangeMod =
    root.JFFLAtlasCenterRange ||
    (typeof require === 'function' ? require('./center-range.js') : null);
  const followMod =
    root.JFFLAtlasCenterFollow ||
    (typeof require === 'function' ? require('./center-follow.js') : null);

  const RECAP_URL = '../data/center/draft-recap-2026.json';
  const SNAPSHOT_URL = '../data/center/draft-snapshot-2027.json';
  const RECAP_SCHEMA = 'wb04b3-recap-1';
  const SNAPSHOT_QUERY_SCHEMA = 'wb04b3-snapshot-query-1';
  const LEAGUE_TABS = [
    { slug: 'elite', label: '精英盟 · 蛇形实际顺位' },
    { slug: 'salarycap', label: '工资帽盟 · 拍卖实际成交' },
  ];
  const SNAPSHOT_EMPTY_TEXT = '选秀快照尚未录入';
  const CORE_NOT_LISTED_TEXT = '当前核心名单未收录';
  const RECAP_EMPTY_TEXT = '2026 选秀复盘数据尚未接入（来源文件未提供）';
  const SNAPSHOT_POS_FILTERS = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K', 'D/ST'];
  const UNSELECTED_PREVIEW_LIMIT = 30;
  const DEFAULT_SNAKE = { teams: 16, slot: 1, rounds: 5, jump: 1 };

  function normalizeText(value) {
    return String(value ?? '')
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}/]+/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function queryTokens(query) {
    const norm = normalizeText(query);
    return norm ? norm.split(' ').filter(Boolean) : [];
  }

  function tokensMatch(haystack, tokens) {
    if (!tokens.length) return true;
    const words = String(haystack || '').split(' ');
    return tokens.every((token) =>
      words.some((word) => word.startsWith(token) || (token.length >= 3 && word.includes(token)))
    );
  }

  function displayNumber(value) {
    if (value === null || value === undefined || value === '') return '—';
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) return '—';
      return String(value);
    }
    const text = String(value).trim();
    if (!text) return '—';
    const num = Number(text);
    if (Number.isFinite(num) && String(num) === text) return num === 0 ? '0' : text;
    return text;
  }

  function formatNumber(value) {
    if (value === null || value === undefined || value === '') return '—';
    const num = Number(value);
    if (!Number.isFinite(num)) return '—';
    const rounded = Math.round(num * 100) / 100;
    const [intPart, decPart] = String(Math.abs(rounded)).split('.');
    const withCommas = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    const sign = rounded < 0 ? '-' : '';
    return `${sign}${withCommas}${decPart ? `.${decPart}` : ''}`;
  }

  function moneyText(value) {
    if (value === null || value === undefined || value === '') return '—';
    const num = Number(value);
    if (!Number.isFinite(num)) return '—';
    return `$${formatNumber(num)}`;
  }

  function formatUtcWithOffset(iso, opts = {}) {
    if (!iso) return '—';
    const date = new Date(String(iso));
    if (Number.isNaN(date.getTime())) return '—';
    const pad = (n) => String(n).padStart(2, '0');
    const utc = `${date.getUTCFullYear()}/${pad(date.getUTCMonth() + 1)}/${pad(date.getUTCDate())} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())} UTC`;
    const utils = root.JFFLUtils;
    let local = '';
    let offset = 'UTC';
    if (utils?.formatLocalStamp && utils?.tzLabel) {
      local = utils.formatLocalStamp(date, {
        timeZone: opts.timeZone,
        includeTz: true,
        fallback: '—',
      });
      offset = utils.tzLabel(date, opts.timeZone);
    } else {
      let tz = opts.timeZone;
      if (!tz) {
        try {
          tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
        } catch {
          tz = 'Asia/Shanghai';
        }
      }
      try {
        const parts = new Intl.DateTimeFormat('en-US', {
          timeZone: tz,
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hourCycle: 'h23',
        }).formatToParts(date);
        const map = {};
        for (const part of parts) {
          if (part.type !== 'literal') map[part.type] = part.value;
        }
        const hh = map.hour === '24' ? '00' : (map.hour || '00').padStart(2, '0');
        const asUtc = Date.UTC(
          Number(map.year),
          Number(map.month) - 1,
          Number(map.day),
          Number(hh),
          Number(map.minute),
          Number(map.second)
        );
        const realUtc = Date.UTC(
          date.getUTCFullYear(),
          date.getUTCMonth(),
          date.getUTCDate(),
          date.getUTCHours(),
          date.getUTCMinutes(),
          date.getUTCSeconds()
        );
        const diffMin = Math.round((asUtc - realUtc) / 60000);
        if (diffMin === 0) {
          offset = 'UTC';
        } else {
          const sign = diffMin > 0 ? '+' : '-';
          const absMin = Math.abs(diffMin);
          const oh = Math.floor(absMin / 60);
          const om = absMin % 60;
          offset = `UTC${sign}${oh}${om ? ':' + pad(om) : ''}`;
        }
        local = `${map.year}/${pad(map.month)}/${pad(map.day)} ${hh}:${pad(map.minute)} ${offset}`;
      } catch {
        offset = 'UTC';
      }
    }
    if (offset === 'UTC' || !local) return utc;
    return `${utc}（${local}）`;
  }

  function validateRecapDoc(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (doc.schema !== RECAP_SCHEMA) return false;
    if (doc.state !== undefined && typeof doc.state !== 'string') return false;
    if (!doc.leagues || typeof doc.leagues !== 'object' || Array.isArray(doc.leagues)) return false;
    for (const slug of Object.keys(doc.leagues)) {
      const league = doc.leagues[slug];
      if (!league || typeof league !== 'object' || Array.isArray(league)) return false;
      if (!Array.isArray(league.events)) return false;
    }
    if (doc.search !== undefined) {
      if (!doc.search || typeof doc.search !== 'object' || Array.isArray(doc.search)) return false;
      if (doc.search.unselected !== undefined && !Array.isArray(doc.search.unselected))
        return false;
    }
    return true;
  }

  function validateSnapshotQuery(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (doc.schema !== SNAPSHOT_QUERY_SCHEMA) return false;
    if (typeof doc.state !== 'string') return false;
    if (doc.state === 'ok' && !Array.isArray(doc.rows)) return false;
    return true;
  }

  function eventSearchText(event) {
    return normalizeText(
      [
        event.playerName,
        event.position,
        root.JFFLAtlasCenterList?.searchExtras?.(event.playerName, event.teamAbbrev),
        event.teamName,
        event.teamAbbrev,
        event.eligiblePositions ? event.eligiblePositions.join(' ') : '',
      ].join(' ')
    );
  }

  function poolSearchText(item) {
    return normalizeText(
      [
        item.name,
        item.position,
        root.JFFLAtlasCenterList?.searchExtras?.(item.name, item.teamAtRead),
        item.teamAtRead,
        item.eligiblePositions ? item.eligiblePositions.join(' ') : '',
      ].join(' ')
    );
  }

  function eventKey(event) {
    const id = String(event.espnPlayerId ?? '').trim();
    return id ? `espn:${id}` : `event:${String(event.sourceEventId ?? '').trim()}`;
  }

  function teamLabelOf(event) {
    return event.teamName || event.teamAbbrev || '—';
  }

  function matchesTeam(value, team) {
    if (!team) return true;
    return teamLabelOf(value) === team || String(value.teamAbbrev || '') === team;
  }

  function snakeAllowedFor(header, leagueSlug) {
    const draftType = String(header?.draftType || '').toUpperCase();
    if (draftType === 'AUCTION') return false;
    if (leagueSlug === 'salarycap') return false;
    return true;
  }

  function normalizeSnakeSettings(raw, header) {
    const source = raw && typeof raw === 'object' ? raw : {};
    const toInt = (value, fallback) => {
      if (value === '' || value === null || value === undefined) return fallback;
      const num = Number(value);
      return Number.isInteger(num) ? num : NaN;
    };
    const headerTeams = Number(header?.teamCount);
    const teams = toInt(
      source.teams,
      Number.isInteger(headerTeams) && headerTeams > 0 ? headerTeams : DEFAULT_SNAKE.teams
    );
    const slot = toInt(source.slot, DEFAULT_SNAKE.slot);
    const rounds = toInt(source.rounds, DEFAULT_SNAKE.rounds);
    const jump = toInt(source.jump, DEFAULT_SNAKE.jump);
    const errors = [];
    if (!Number.isInteger(teams) || teams < 2 || teams > 32) errors.push('teams');
    if (!Number.isInteger(slot) || slot < 1 || (Number.isInteger(teams) && slot > teams))
      errors.push('slot');
    if (!Number.isInteger(rounds) || rounds < 1 || rounds > 60) errors.push('rounds');
    if (!Number.isInteger(jump) || jump < 1 || (Number.isInteger(rounds) && jump > rounds))
      errors.push('jump');
    return { teams, slot, rounds, jump, valid: errors.length === 0, errors };
  }

  /** 第 r 轮（1 起）第 s 顺位：奇数轮 s，偶数轮 N+1-s；非法参数返回 null。 */
  function snakePick(round, settings) {
    const n = Number(settings?.teams);
    const s = Number(settings?.slot);
    const r = Number(round);
    if (!Number.isInteger(n) || n < 1 || !Number.isInteger(s) || s < 1 || s > n) return null;
    if (!Number.isInteger(r) || r < 1) return null;
    return (r - 1) * n + (r % 2 === 1 ? s : n + 1 - s);
  }

  function snakePicks(settings) {
    const normalized = normalizeSnakeSettings(settings, null);
    if (!normalized.valid) return [];
    const out = [];
    for (let round = 1; round <= normalized.rounds; round += 1) {
      out.push({ round, pick: snakePick(round, normalized) });
    }
    return out;
  }

  function buildRecapView(doc, options = {}) {
    const leagues = (doc && doc.leagues) || {};
    const slug = LEAGUE_TABS.some((tab) => tab.slug === options.league)
      ? options.league
      : LEAGUE_TABS[0].slug;
    const league = leagues[slug];
    if (!league) {
      return {
        slug,
        missing: true,
        draftType: slug === 'salarycap' ? 'AUCTION' : 'SNAKE',
        events: [],
        totalEvents: 0,
        selectedCount: 0,
        queryActive: false,
        unselectedTotal: 0,
        unselected: [],
        poolAvailable: false,
        poolScope: '',
        priceSort: '',
        teamOptions: [],
        positionOptions: [],
        roundOptions: [],
        highlightTeam: '',
        activePositions: [],
        activeTeam: '',
        activeRound: '',
        bidMin: null,
        bidMax: null,
        filteredBidTotal: 0,
        filteredBidCount: 0,
        leagueTotalBid: 0,
        maxBid: league?.maxBid ?? null,
      };
    }
    const draftType = String(league.draftType || '').toUpperCase();
    const tokens = queryTokens(options.query);
    const queryActive = tokens.length > 0;
    const allEvents = Array.isArray(league.events) ? league.events.slice() : [];
    const roundOptions = [
      ...new Set(
        allEvents.map((event) => Number(event.roundId)).filter((r) => Number.isInteger(r) && r > 0)
      ),
    ].sort((a, b) => a - b);
    const positionOptions = [
      ...new Set(
        allEvents
          .map((event) =>
            String(event.position || '')
              .trim()
              .toUpperCase()
          )
          .filter(Boolean)
      ),
    ].sort();
    const teamOptions = [
      ...new Set(
        allEvents.map((event) => teamLabelOf(event)).filter((name) => name && name !== '—')
      ),
    ].sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'));
    const activeRoundRaw = Number(options.round);
    const activeRound =
      Number.isInteger(activeRoundRaw) && activeRoundRaw > 0 ? String(activeRoundRaw) : '';
    const activePositions = [
      ...new Set(
        (Array.isArray(options.positions) ? options.positions : [options.position])
          .map((pos) =>
            String(pos ?? '')
              .trim()
              .toUpperCase()
          )
          .filter(Boolean)
      ),
    ];
    const activeTeam = String(options.team || '').trim();
    const bidMinRaw =
      options.bidMin === '' || options.bidMin == null ? null : Number(options.bidMin);
    const bidMaxRaw =
      options.bidMax === '' || options.bidMax == null ? null : Number(options.bidMax);
    const bidMin = Number.isFinite(bidMinRaw) ? bidMinRaw : null;
    const bidMax = Number.isFinite(bidMaxRaw) ? bidMaxRaw : null;
    const highlightTeam = String(options.highlightTeam || '').trim();

    let events = allEvents.filter((event) => {
      if (queryActive && !tokensMatch(eventSearchText(event), tokens)) return false;
      if (activeRound && String(event.roundId ?? '') !== activeRound) return false;
      if (
        activePositions.length &&
        !activePositions.includes(
          String(event.position || '')
            .trim()
            .toUpperCase()
        )
      )
        return false;
      if (activeTeam && !matchesTeam(event, activeTeam)) return false;
      if (draftType === 'AUCTION') {
        const bid = Number(event.bidAmount);
        if (bidMin !== null && !(Number.isFinite(bid) && bid >= bidMin)) return false;
        if (bidMax !== null && !(Number.isFinite(bid) && bid <= bidMax)) return false;
      }
      return true;
    });
    let priceSort = '';
    if (draftType === 'AUCTION') {
      priceSort =
        options.priceSort === 'asc' || options.priceSort === 'desc' ? options.priceSort : '';
      if (priceSort) {
        events.sort((a, b) => {
          const diff = (Number(a.bidAmount) || 0) - (Number(b.bidAmount) || 0);
          if (diff !== 0) return priceSort === 'asc' ? diff : -diff;
          return (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0);
        });
      } else {
        events.sort((a, b) => (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0));
      }
    } else {
      events.sort((a, b) => {
        const diff = (Number(a.overallPickNumber) || 0) - (Number(b.overallPickNumber) || 0);
        return diff !== 0 ? diff : (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0);
      });
    }

    let unselected = [];
    let unselectedTotal = 0;
    let poolAvailable = true;
    let poolScope = '';
    if (queryActive) {
      const drafted = new Set(
        allEvents.map((event) => String(event.espnPlayerId ?? '')).filter(Boolean)
      );
      const search = doc && doc.search && typeof doc.search === 'object' ? doc.search : null;
      if (search) {
        poolScope = typeof search.scope === 'string' ? search.scope : '';
        const block = Array.isArray(search.unselected) ? search.unselected : [];
        const blockTokens = queryTokens(search.query ?? options.query);
        const selectedSearch =
          !search.query ||
          !blockTokens.length ||
          tokensMatch(normalizeText(search.query), blockTokens);
        if (selectedSearch) {
          unselectedTotal = Number.isFinite(Number(search.unselectedTotal))
            ? Number(search.unselectedTotal)
            : block.length;
          unselected = block.slice(0, UNSELECTED_PREVIEW_LIMIT);
          poolAvailable = search.poolAvailable !== false;
        } else {
          poolAvailable = search.poolAvailable !== false;
        }
      } else {
        const pool = Array.isArray(doc?.searchPool) ? doc.searchPool : [];
        if (!pool.length) {
          poolAvailable = false;
        } else {
          const hits = pool.filter(
            (item) =>
              !drafted.has(String(item.sourcePlayerId ?? '')) &&
              tokensMatch(poolSearchText(item), tokens)
          );
          unselectedTotal = hits.length;
          unselected = hits.slice(0, UNSELECTED_PREVIEW_LIMIT);
        }
      }
    }

    let filteredBidTotal = 0;
    let filteredBidCount = 0;
    let allBidTotal = 0;
    let maxBidValue = -Infinity;
    for (const event of allEvents) {
      const bid = Number(event.bidAmount);
      if (Number.isFinite(bid)) {
        allBidTotal += bid;
        if (bid > maxBidValue) maxBidValue = bid;
      }
    }
    for (const event of events) {
      const bid = Number(event.bidAmount);
      if (Number.isFinite(bid)) {
        filteredBidTotal += bid;
        filteredBidCount += 1;
      }
    }
    const leagueTotalBid = Number.isFinite(Number(league.totalBid))
      ? Number(league.totalBid)
      : allBidTotal;
    const maxBid = Number.isFinite(Number(league.maxBid))
      ? Number(league.maxBid)
      : Number.isFinite(maxBidValue)
        ? maxBidValue
        : null;

    return {
      slug,
      missing: false,
      name: league.name || slug,
      draftType,
      events,
      totalEvents: allEvents.length,
      selectedCount: events.length,
      queryActive,
      unselectedTotal,
      unselected,
      poolAvailable,
      poolScope,
      priceSort,
      teamOptions,
      positionOptions,
      roundOptions,
      activeRound,
      activePositions,
      activeTeam,
      bidMin,
      bidMax,
      highlightTeam,
      filteredBidTotal,
      filteredBidCount,
      leagueTotalBid,
      maxBid,
      startAtUTC: league.startAtUTC || null,
      completeAtUTC: league.completeAtUTC || null,
      timeNote: league.timeNote || '',
      pickCount: league.pickCount,
      teamCount: league.teamCount,
      rounds: league.rounds,
      totalBid: leagueTotalBid,
      reconciled: Boolean(league.reconciliation && league.reconciliation.reconciled),
      diffCount:
        (league.reconciliation &&
          league.reconciliation.diffs &&
          league.reconciliation.diffs.length) ||
        0,
    };
  }

  function leagueMetaMarkup(view) {
    const parts = [];
    parts.push(
      `<span>${esc(view.name || view.slug)}</span>`,
      `<span>记录 ${esc(String(view.pickCount ?? view.totalEvents))} 条</span>`,
      `<span>队伍 ${esc(String(view.teamCount ?? '—'))}</span>`
    );
    if (view.rounds != null) parts.push(`<span>轮次 ${esc(String(view.rounds))}</span>`);
    if (view.draftType === 'AUCTION') {
      parts.push(
        `<span>全盟合计 ${esc(moneyText(view.totalBid))}</span>`,
        `<span>最高 ${esc(moneyText(view.maxBid))}</span>`,
        `<span data-recap-subtotal="true">当前筛选 ${esc(String(view.filteredBidCount))} 条 · 小计 ${esc(moneyText(view.filteredBidTotal))}</span>`
      );
    } else {
      parts.push(
        `<span data-recap-subtotal="true">当前筛选 ${esc(String(view.selectedCount))} 签 / 全盟 ${esc(String(view.pickCount ?? view.totalEvents))} 签</span>`
      );
    }
    parts.push(
      view.reconciled
        ? '<span class="center-recap-ok" data-recap-reconciled="ok">对账通过</span>'
        : `<span class="center-recap-warn" data-recap-reconciled="diff">对账差异 ${esc(String(view.diffCount))} 项</span>`
    );
    return `<div class="center-recap-meta">${parts.join('')}</div>`;
  }

  function recapTimeMarkup(view) {
    if (view.draftType === 'AUCTION') {
      return (
        `<p class="center-recap-time" data-recap-time="auction">` +
        `结束时间：${esc(formatUtcWithOffset(view.completeAtUTC))} · ${esc(view.timeNote || '仅取得结束时间，不反推开选时间')}` +
        '</p>'
      );
    }
    return (
      `<p class="center-recap-time" data-recap-time="snake">` +
      `开选时间：${esc(formatUtcWithOffset(view.startAtUTC))} · 结束时间：${esc(formatUtcWithOffset(view.completeAtUTC))}` +
      (view.timeNote ? ` · ${esc(view.timeNote)}` : '') +
      '</p>'
    );
  }

  function optionsWithAll(label, options, active, emptyLabel) {
    const head = `<option value="">${esc(label)}${emptyLabel ? `（${esc(emptyLabel)}）` : ''}</option>`;
    return (
      head +
      options
        .map(({ value, label: text }) => {
          const selected = String(active) === String(value) ? ' selected' : '';
          return `<option value="${esc(String(value))}"${selected}>${esc(text)}</option>`;
        })
        .join('')
    );
  }

  function recapFilterControls(view, model) {
    const isAuction = view.draftType === 'AUCTION';
    const posOptions = view.positionOptions.length ? view.positionOptions : SNAPSHOT_POS_FILTERS;
    const activePosition = view.activePositions.length === 1 ? view.activePositions[0] : '';
    const teamList = view.teamOptions.map((team) => ({ value: team, label: team }));
    let html =
      '<div class="center-recap-filters" data-recap-filters="true" role="group" aria-label="复盘筛选">';
    if (!isAuction) {
      html +=
        `<label class="center-filter-field"><span>轮次</span><select class="atlas-select" data-recap-filter="round" aria-label="按轮次筛选">` +
        optionsWithAll(
          '全部轮次',
          view.roundOptions.map((round) => ({ value: round, label: `第 ${round} 轮` })),
          view.activeRound,
          ''
        ) +
        '</select></label>';
    }
    html +=
      `<label class="center-filter-field"><span>位置</span><select class="atlas-select" data-recap-filter="position" aria-label="按位置筛选">` +
      optionsWithAll(
        '全部位置',
        posOptions.map((pos) => ({ value: pos, label: pos })),
        activePosition,
        ''
      ) +
      '</select></label>' +
      `<label class="center-filter-field"><span>选中队伍</span><select class="atlas-select" data-recap-filter="team" aria-label="按选中队伍筛选">` +
      optionsWithAll('全部队伍', teamList, view.activeTeam, '') +
      '</select></label>' +
      `<label class="center-filter-field"><span>高亮队伍</span><select class="atlas-select" data-recap-filter="highlightTeam" aria-label="高亮指定队伍的选中行">` +
      optionsWithAll('不高亮', teamList, view.highlightTeam, '') +
      '</select></label>';
    if (isAuction) {
      const sortButton = (value, label) => {
        const active = view.priceSort === value ? 'true' : 'false';
        return `<button type="button" class="atlas-sub-pill" data-center-action="recap-price-sort" data-recap-sort="${value}" aria-pressed="${active}">${esc(label)}</button>`;
      };
      html +=
        `<label class="center-filter-field center-filter-bid"><span>成交价 ≥</span><input type="number" min="0" step="1" class="atlas-input center-bid-input" data-recap-filter="bidMin" value="${esc(model.bidMin ?? '')}" placeholder="最低" aria-label="最低实际成交价" /></label>` +
        `<label class="center-filter-field center-filter-bid"><span>成交价 ≤</span><input type="number" min="0" step="1" class="atlas-input center-bid-input" data-recap-filter="bidMax" value="${esc(model.bidMax ?? '')}" placeholder="最高" aria-label="最高实际成交价" /></label>` +
        `<div class="center-recap-sort" role="group" aria-label="成交价排序">` +
        sortButton('', '原始成交顺序') +
        sortButton('desc', '成交价高→低') +
        sortButton('asc', '成交价低→高') +
        '</div>';
    } else {
      html +=
        '<div class="center-recap-sort"><span class="center-sort-current">按实际总顺位升序</span></div>';
    }
    html += '</div>';
    return html;
  }

  function renderRecapDetail(event, model) {
    if (!event) return '';
    const hasAtlas = Boolean(event.hasAtlas && event.atlasId);
    const atlas = hasAtlas
      ? `<a class="center-player-link" href="./?league=${encodeURIComponent(String(model.league || ''))}&player=${encodeURIComponent(String(event.atlasId || ''))}" data-center-action="player" data-center-player-id="${esc(eventKey(event))}">打开球员图鉴</a>`
      : '<span data-recap-detail="no-atlas">暂无球员图鉴（不会发起图鉴请求）</span>';
    const fields = [
      ['球员', event.playerName || '—'],
      ['位置', event.position || '—'],
      ['位置资格', (event.eligiblePositions || []).join('/') || '—'],
      ['选中队伍', teamLabelOf(event)],
      ['当前 NFL 球队', event.currentTeam || 'FA'],
      ['选秀年', '2026'],
    ];
    if (model.draftType === 'AUCTION') {
      fields.push(['实际成交价', moneyText(event.bidAmount)]);
    } else {
      fields.push(
        ['总顺位', event.overallPickNumber == null ? '—' : `#${event.overallPickNumber}`],
        ['轮次与轮内签', `R${event.roundId ?? '—'} · 第 ${event.roundPickNumber ?? '—'} 签`]
      );
    }
    fields.push(['交易/归属说明', '按实际选秀事件展示，不推算交易后的归属']);
    return (
      '<div class="center-recap-detail" data-recap-detail-key="' +
      esc(eventKey(event)) +
      '"><div class="center-recap-detail-head"><h3>' +
      esc(event.playerName || '（未知球员）') +
      '</h3><button type="button" class="button ghost" data-center-action="close-recap-detail">关闭摘要</button></div>' +
      atlas +
      '<dl class="center-base-detail-fields">' +
      fields
        .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(String(value))}</dd></div>`)
        .join('') +
      '</dl><p class="center-source-note">基础摘要仅展示已接入字段；缺失值显示 —，真实零显示 0。</p></div>'
    );
  }

  function renderRecapPanel(model = {}) {
    const status = model.status || (model.doc ? 'ready' : 'idle');
    const tabs = LEAGUE_TABS.map((tab) => {
      const active = (model.league || LEAGUE_TABS[0].slug) === tab.slug ? 'true' : 'false';
      return `<button type="button" class="atlas-pos-tab center-recap-tab" data-center-action="recap-league" data-recap-league="${esc(tab.slug)}" aria-pressed="${active}">${esc(tab.label)}</button>`;
    }).join('');
    const head = `<div class="center-recap-head"><div class="center-recap-tabs" role="group" aria-label="2026 选秀复盘联盟">${tabs}</div><span class="center-recap-overline">2026 选秀复盘 · 仅实际选秀记录</span></div>`;
    if (status === 'loading') {
      return `${head}<p class="center-recap-empty">正在读取 2026 选秀复盘数据…</p>`;
    }
    if (status !== 'ready' || !model.doc) {
      if (status === 'error') {
        const msg = model.error && model.error.message ? model.error.message : '读取失败';
        return (
          head +
          `<p class="center-recap-empty" data-recap-state="error">2026 选秀复盘读取失败：${esc(msg)}。</p>` +
          '<button type="button" class="button ghost center-retry" data-center-action="retry-recap">重试选秀复盘</button>'
        );
      }
      return `${head}<p class="center-recap-empty" data-recap-state="idle">正在准备读取 2026 选秀复盘数据…</p>`;
    }
    const doc = model.doc;
    if (doc.state === 'empty') {
      const reason = doc.reason ? `（${doc.reason}）` : '';
      const msg =
        doc.reason === 'league_not_in_recap'
          ? '该联盟复盘数据缺失（未验收），不补造记录。'
          : `${RECAP_EMPTY_TEXT}${reason}`;
      return `${head}<p class="center-recap-empty" data-recap-state="unavailable">${esc(msg)}</p>`;
    }
    const query = model.query || '';
    const view = buildRecapView(doc, {
      league: model.league,
      query,
      priceSort: model.priceSort,
      round: model.round,
      positions: model.positions,
      position: model.position,
      team: model.team,
      highlightTeam: model.highlightTeam,
      bidMin: model.bidMin,
      bidMax: model.bidMax,
    });
    if (view.missing) {
      return `${head}<p class="center-recap-empty" data-recap-state="missing-league">该联盟复盘数据缺失（未验收），不补造记录。</p>`;
    }
    const isAuction = view.draftType === 'AUCTION';
    const columns = isAuction
      ? ['关注', '成交顺序', '球员', '位置', '选中队伍', '实际成交价']
      : ['关注', '总顺位', '轮次与轮内签', '球员', '位置', '选中队伍'];
    const compareOpen = Boolean(model.compareOpen);
    const columnsWithCompare = compareOpen ? ['对比', ...columns] : columns;
    const headRow = columnsWithCompare
      .map((label) => `<th scope="col">${esc(label)}</th>`)
      .join('');
    const followList = Array.isArray(model.followList) ? model.followList : [];
    const compareList = Array.isArray(model.compareList) ? model.compareList : [];
    const selectedEvent = model.detailKey
      ? view.events.find((event) => eventKey(event) === model.detailKey)
      : null;

    const rows = view.events
      .map((event) => {
        const team = teamLabelOf(event);
        const key = eventKey(event);
        const followed = followList.includes(key);
        const compared = compareList.includes(key);
        const highlighted =
          view.highlightTeam &&
          (matchesTeam(event, view.highlightTeam) || team === view.highlightTeam);
        const highlightClass = highlighted ? ' is-highlighted' : '';
        const highlightTag = highlighted
          ? '<span class="center-status-tag" data-recap-highlight="true">指定队伍选中</span>'
          : '';
        const followCell = `<button type="button" class="center-follow-btn" data-center-action="toggle-follow" data-base-key="${esc(key)}" data-name="${esc(event.playerName || '')}" data-pos="${esc(event.position || '')}" aria-pressed="${followed ? 'true' : 'false'}" title="${followed ? '取消关注' : '关注'}">${followed ? '★' : '☆'}<span class="sr-only">${followed ? '取消关注' : '关注'}</span></button>`;
        const compareCell = compareOpen
          ? `<td class="c-compare"><input type="checkbox" class="center-row-check" data-center-action="compare-check" data-base-key="${esc(key)}" data-name="${esc(event.playerName || '')}" data-pos="${esc(event.position || '')}" aria-label="将${esc(event.playerName || '该球员')}加入对比" ${compared ? 'checked' : ''} /></td>`
          : '';
        const hasAtlas = Boolean(event.hasAtlas && event.atlasId);
        const nameCell = hasAtlas
          ? `<a class="center-player-link" href="./?league=${encodeURIComponent(String(model.league || ''))}&player=${encodeURIComponent(String(event.atlasId || ''))}" data-center-action="player" data-center-player-id="${esc(key)}">${esc(event.playerName || '—')}</a>`
          : `<button type="button" class="center-player-button" data-center-action="recap-detail" data-recap-detail="${esc(String(event.sourceEventId ?? ''))}" data-recap-key="${esc(key)}" title="查看基础摘要（暂无球员图鉴）">${esc(event.playerName || '—')}</button>`;
        const nameBlock = `<div class="center-player-cell"><span class="avatar avatar-empty" aria-hidden="true"></span>${nameCell}${highlightTag}</div>`;
        const compareTd = compareOpen ? compareCell : '';
        const followTd = `<td class="c-follow">${followCell}</td>`;
        if (isAuction) {
          return (
            `<tr class="center-row center-recap-row${highlightClass}" data-recap-event="${esc(event.sourceEventId)}" data-recap-key="${esc(key)}">` +
            compareTd +
            followTd +
            `<td>${esc(String(event.sourceOrder ?? '—'))}</td>` +
            `<td>${nameBlock}</td>` +
            `<td>${esc(event.position || '—')}</td>` +
            `<td>${esc(team)}</td>` +
            `<td class="c-money">${esc(moneyText(event.bidAmount))}</td>` +
            '</tr>'
          );
        }
        return (
          `<tr class="center-row center-recap-row${highlightClass}" data-recap-event="${esc(event.sourceEventId)}" data-recap-key="${esc(key)}">` +
          compareTd +
          followTd +
          `<td>${esc(String(event.overallPickNumber ?? '—'))}</td>` +
          `<td>${esc(`R${event.roundId ?? '—'} · 第 ${event.roundPickNumber ?? '—'} 签`)}</td>` +
          `<td>${nameBlock}</td>` +
          `<td>${esc(event.position || '—')}</td>` +
          `<td>${esc(team)}</td>` +
          '</tr>'
        );
      })
      .join('');

    let searchNote = '';
    if (view.queryActive) {
      searchNote = `<p class="center-recap-search-note" data-recap-search="selected">搜索「${esc(String(query || '').trim())}」：实际选中 ${esc(String(view.selectedCount))} 条（仅以下为真实成交/选中记录，不改变复盘总签数 ${esc(String(view.pickCount ?? view.totalEvents))}）。</p>`;
      const scopeNote = view.poolScope === 'core' ? '当前检索范围为允许展示的核心名单；' : '';
      if (view.unselectedTotal > 0) {
        const items = view.unselected
          .map(
            (item) =>
              `<li>${esc(item.name || '—')} <small>${esc(item.position || '—')} · ${esc(item.teamAtRead || 'FA')}</small></li>`
          )
          .join('');
        const more =
          view.unselectedTotal > view.unselected.length
            ? `<p data-recap-unselected-more="true">仅预览前 ${view.unselected.length} 人，其余 ${view.unselectedTotal - view.unselected.length} 人请缩小搜索词。</p>`
            : '';
        const poolLabel = view.poolScope === 'core' ? '仅核心名单内匹配' : '仅池内匹配';
        searchNote += `<div class="center-recap-unselected" data-recap-unselected="true"><p>未选中（${poolLabel}，共 ${esc(String(view.unselectedTotal))} 人，不插入成交记录）：</p>${more}<ul>${items}</ul></div>`;
      } else if (!view.poolAvailable) {
        searchNote +=
          '<p class="center-recap-search-note" data-recap-search="pool-unavailable">身份池检索未接入，仅搜索已选中的实际记录；未命中不代表落选。</p>';
      } else if (view.selectedCount === 0) {
        searchNote += `<p class="center-recap-search-note" data-recap-search="core-not-listed">${esc(CORE_NOT_LISTED_TEXT)}：${esc(scopeNote)}未找到匹配的实际选中记录或核心名单球员；未收录不代表 ESPN 无此球员，也不代表未被选中。</p>`;
      }
    }
    const emptyText = view.queryActive
      ? `${CORE_NOT_LISTED_TEXT}：没有符合搜索条件的实际选中记录。`
      : '没有符合当前筛选条件的实际选中记录。';
    const body =
      rows ||
      `<tr><td colspan="${columnsWithCompare.length}" class="empty-state center-empty">${esc(emptyText)}</td></tr>`;
    const detailHtml = selectedEvent
      ? renderRecapDetail(selectedEvent, { league: model.league, draftType: view.draftType })
      : '';
    const emptyNote = !view.totalEvents
      ? '<p class="center-recap-empty" data-recap-state="empty-league">该联盟暂无实际选秀记录。</p>'
      : '';
    return (
      head +
      leagueMetaMarkup(view) +
      recapTimeMarkup(view) +
      recapFilterControls(view, model) +
      searchNote +
      emptyNote +
      `<div class="center-table-wrap"><table class="center-table center-recap-table" aria-label="2026 选秀复盘记录"><thead><tr>${headRow}</tr></thead><tbody>${body}</tbody></table></div>` +
      detailHtml +
      `<p class="center-source-note">仅展示实际选秀记录；已隐藏模拟顺位设置与预测红线；不推算交易后的选秀归属；${isAuction ? '金额列为实际成交价；' : ''}不展示 ADP、参考价、建议价或评分；选中队伍为选秀时队伍，当前 NFL 球队见摘要。</p>`
    );
  }

  function marketAvailability(doc) {
    const header = doc?.header || {};
    const fields = Array.isArray(header.displayScope?.fields) ? header.displayScope.fields : null;
    const rawRows = Array.isArray(doc?.rows) ? doc.rows : [];
    const has = (key) =>
      rawRows.some((row) => row && Object.prototype.hasOwnProperty.call(row, key));
    const authorized = (key) => !fields || fields.includes(key);
    const hasSourceTime = Boolean(header.sourceAsOf);
    return {
      adp: hasSourceTime && authorized('adp') && has('adp'),
      price: hasSourceTime && authorized('referencePrice') && has('referencePrice'),
      currency: hasSourceTime && authorized('currency') && has('currency'),
      sourceTime: hasSourceTime,
    };
  }

  function renderSnapshotPanel(model = {}) {
    const status = model.status || (model.doc ? 'ready' : 'idle');
    const head =
      '<div class="center-recap-head"><span class="center-recap-overline">2027 选秀排名快照 · 按展示排名浏览</span></div>';
    if (status === 'loading') {
      return `${head}<p class="center-recap-empty" data-snapshot-state="loading">正在读取 2027 选秀快照…</p>`;
    }
    const doc = model.doc;
    if (status === 'error') {
      const msg = model.error && model.error.message ? model.error.message : '读取失败';
      return (
        head +
        `<p class="center-recap-empty" data-snapshot-state="error">2027 选秀快照读取失败：${esc(msg)}。</p>` +
        '<button type="button" class="button ghost center-retry" data-center-action="retry-snapshot">重试选秀快照</button>'
      );
    }
    if (!doc || status !== 'ready' || doc.state !== 'ok') {
      const reason =
        doc && doc.state === 'empty' && doc.reason && doc.reason !== 'no_snapshot_for_query'
          ? `（${doc.reason}）`
          : '';
      return `${head}<p class="center-recap-empty" data-snapshot-state="empty">${esc(SNAPSHOT_EMPTY_TEXT)}${esc(reason)}</p>`;
    }
    const rows = rangeMod ? rangeMod.normalizeRows(doc.rows, { lookup: model.lookup }) : [];
    const board = rangeMod
      ? rangeMod.buildBoard(rows, {
          range: model.range,
          query: model.query,
          positions: model.positions,
          team: model.team,
        })
      : {
          matched: [],
          range: 400,
          rangeLabel: '前 400',
          rankedTotal: rows.length,
          unrankedTotal: 0,
          queryActive: false,
        };
    const header = doc.header || {};
    const market = marketAvailability(doc);
    const pills = rangeMod
      ? rangeMod.RANGE_OPTIONS.map((opt) => {
          const active = String(board.range) === String(opt) ? 'true' : 'false';
          const label =
            opt === 'all'
              ? `核心库内全部有排名（${board.rankedTotal}）`
              : `${rangeMod.RANGE_LABELS[opt]}`;
          return `<button type="button" class="atlas-sub-pill center-range-pill" data-center-action="range" data-center-range="${esc(String(opt))}" aria-pressed="${active}">${esc(label)}</button>`;
        }).join('')
      : '';
    const activePositions = (Array.isArray(model.positions) ? model.positions : [])
      .map((pos) =>
        String(pos || '')
          .trim()
          .toUpperCase()
      )
      .filter(Boolean);
    const posPills = SNAPSHOT_POS_FILTERS.map((pos) => {
      const active = activePositions.includes(pos) ? 'true' : 'false';
      return `<button type="button" class="atlas-sub-pill center-snapshot-pos-pill" data-center-action="pos" data-center-pos="${esc(pos)}" aria-pressed="${active}">${esc(pos)}</button>`;
    }).join('');

    const snakeEnabled = snakeAllowedFor(header, model.league);
    const snake = snakeEnabled
      ? normalizeSnakeSettings(model.snake, header)
      : { teams: 0, slot: 0, rounds: 0, jump: 0, valid: false, errors: [] };
    let snakeHtml = '';
    let targetPick = null;
    if (snakeEnabled) {
      const pickList = snake.valid ? snakePicks(snake) : [];
      const pickItems = pickList
        .map(
          (item) =>
            `<span class="center-snake-pick${item.round === snake.jump ? ' is-target' : ''}" data-snake-pick="${item.round}" data-snake-round="${item.round}">第 ${item.round} 轮 · #${item.pick}</span>`
        )
        .join('');
      const jumpOptions = [];
      const maxJump = Math.max(1, Math.min(Number.isInteger(snake.rounds) ? snake.rounds : 1, 60));
      for (let r = 1; r <= maxJump; r += 1) {
        jumpOptions.push(
          `<option value="${r}"${r === snake.jump ? ' selected' : ''}>第 ${r} 轮</option>`
        );
      }
      const invalid = snake.valid
        ? ''
        : `<p class="center-snake-error" data-snake-invalid="true" role="alert">蛇形设置无效：请检查队数 N（2–32）、顺位 s（1≤s≤N）、轮数（1–60）与轮次跳转。</p>`;
      snakeHtml =
        `<details class="center-snake-settings" data-snake-settings="true"><summary>蛇形选秀设置与签位计算（16 队示例：第 10 顺位为 10 / 23 / 42 / 55 / 74）</summary>` +
        '<div class="center-snake-grid">' +
        `<label class="center-filter-field"><span>队数 N</span><input type="number" class="atlas-input" data-snake-field="teams" min="2" max="32" step="1" value="${esc(String(Number.isInteger(snake.teams) ? snake.teams : ''))}" aria-label="蛇形队数 N" /></label>` +
        `<label class="center-filter-field"><span>顺位 s</span><input type="number" class="atlas-input" data-snake-field="slot" min="1" step="1" value="${esc(String(Number.isInteger(snake.slot) ? snake.slot : ''))}" aria-label="蛇形顺位 s" /></label>` +
        `<label class="center-filter-field"><span>轮数</span><input type="number" class="atlas-input" data-snake-field="rounds" min="1" max="60" step="1" value="${esc(String(Number.isInteger(snake.rounds) ? snake.rounds : ''))}" aria-label="蛇形轮数" /></label>` +
        `<label class="center-filter-field"><span>轮次跳转</span><select class="atlas-select" data-snake-field="jump" aria-label="轮次跳转">${jumpOptions.join('')}</select></label>` +
        '</div>' +
        invalid +
        `<div class="center-snake-picks" data-snake-picks="true">${pickItems || '<span class="center-snake-none">设置有效后显示各轮签位。</span>'}</div>` +
        '<p class="center-source-note">公式：第 r 轮总顺位 = (r−1)×N +（奇数轮取 s，偶数轮取 N+1−s）；仅计算并高亮目标签位，不推算真实 2027 归属。</p>' +
        '</details>';
      if (snake.valid) targetPick = snakePick(snake.jump, snake);
    }

    const columns = ['展示排名', '球员', '位置', '位置资格', '当时球队'];
    if (market.adp) columns.push('ADP');
    if (market.price) columns.push('参考价');
    if (market.currency) columns.push('币种');
    columns.push('缺失说明');
    if (model.compareOpen) columns.unshift('对比');

    const hideNote = !market.sourceTime
      ? '来源时间缺失，ADP / 参考价不展示。'
      : !market.adp || !market.price
        ? 'ADP / 参考价仅在已授权且提供来源时间时展示；当前部分或全部未授权。'
        : '';
    const followList = Array.isArray(model.followList) ? model.followList : [];
    const compareList = Array.isArray(model.compareList) ? model.compareList : [];
    const compareOpen = Boolean(model.compareOpen);
    const limit =
      Number.isInteger(model.limit) && model.limit > 0 ? model.limit : board.matched.length;
    const visible = board.matched.slice(0, limit);
    const hasMore = board.matched.length > visible.length;
    const sortKey = String(model.sortKey || 'displayRank');
    const sortAsc =
      (sortKey === 'displayRank' || sortKey === 'rank') && (model.sortDir || 'asc') === 'asc';
    const filteredNow = Boolean(
      board.queryActive || activePositions.length || (board.team && board.team !== 'ALL')
    );
    const targetInBoard =
      targetPick != null && board.matched.some((row) => row.displayRank === targetPick);
    const targetExists = targetPick != null && rows.some((row) => row.displayRank === targetPick);
    const showRedline = Boolean(
      snakeEnabled && snake.valid && sortAsc && targetPick != null && targetInBoard
    );
    const targetHidden = Boolean(
      snakeEnabled && snake.valid && targetPick != null && targetExists && !targetInBoard
    );
    if (filteredNow && targetHidden) {
      // 明确标注目标签位被筛选隐藏，不把下一名当作实际签位
    }

    const bodyRows = visible
      .map((row) => {
        const key = `espn:${row.id}`;
        const compared = compareList.includes(key);
        const followed = followList.includes(key);
        const flag = row.rangeLabel
          ? `<span class="center-range-flag" data-range-flag="${esc(row.rangeLabel)}">${esc(row.rangeLabel)}</span>`
          : '';
        const pos = row.position || (row.eligiblePositions && row.eligiblePositions[0]) || '—';
        const eligible =
          row.eligiblePositions && row.eligiblePositions.length > 0
            ? row.eligiblePositions.join('/')
            : '—';
        const compareCell = compareOpen
          ? `<td class="c-compare"><input type="checkbox" class="center-row-check" data-center-action="compare-check" data-base-key="${esc(key)}" data-name="${esc(row.name)}" data-pos="${esc(pos)}" aria-label="将${esc(row.name)}加入对比" ${compared ? 'checked' : ''} /></td>`
          : '';
        const followBtn = `<button type="button" class="center-follow-btn" data-center-action="toggle-follow" data-base-key="${esc(key)}" data-name="${esc(row.name)}" data-pos="${esc(pos)}" aria-pressed="${followed ? 'true' : 'false'}" title="${followed ? '取消关注' : '关注'}">${followed ? '★' : '☆'}</button>`;
        const nameBlock = `<div class="center-player-cell">${followBtn}${compareOpen ? '' : ''}<span class="avatar avatar-empty" aria-hidden="true"></span><span class="center-snapshot-name">${esc(row.name)}</span>${flag}</div>`;
        let cells = compareCell;
        cells += `<td>${esc(row.displayRank == null ? '—' : String(row.displayRank))}</td>`;
        cells += `<td>${nameBlock}</td>`;
        cells += `<td>${esc(pos)}</td>`;
        cells += `<td>${esc(eligible)}</td>`;
        cells += `<td>${esc(row.teamAtCaptured || '—')}</td>`;
        if (market.adp) cells += `<td>${esc(displayNumber(row.adp))}</td>`;
        if (market.price) cells += `<td>${esc(displayNumber(row.referencePrice))}</td>`;
        if (market.currency) cells += `<td>${esc(row.currency || '—')}</td>`;
        cells += `<td>${esc(rangeMod ? rangeMod.missingLabel(row) : '—')}</td>`;
        let markup = `<tr class="center-row center-snapshot-row" data-snapshot-row-id="${esc(row.id)}" data-rank-status="${esc(row.rankStatus)}">${cells}</tr>`;
        if (showRedline && row.displayRank === targetPick) {
          markup += `<tr class="center-snake-line" data-snake-line="${targetPick}"><td colspan="${columns.length}"><span class="center-snake-line-label">目标签位 #${esc(String(targetPick))}（第 ${snake.jump} 轮第 ${snake.slot} 顺位）</span></td></tr>`;
        }
        return markup;
      })
      .join('');
    const coreNotListedRow = (() => {
      const label = CORE_NOT_LISTED_TEXT;
      const q = String(model.query || '').trim();
      return `<tr><td colspan="${columns.length}" class="empty-state center-empty" data-snapshot-state="core-not-listed">${esc(label)}${q ? `：未找到「${esc(q)}」` : ''}；未收录不代表 ESPN 无此球员，也不代表未被选中。</td></tr>`;
    })();
    const emptyRow = board.queryActive
      ? coreNotListedRow
      : `<tr><td colspan="${columns.length}" class="empty-state center-empty">没有符合当前筛选条件的快照记录。</td></tr>`;
    const headerCells = columns.map((label) => `<th scope="col">${esc(label)}</th>`).join('');
    const summary = board.queryActive
      ? `核心名单搜索：命中 ${board.matched.length} 条（含范围外 / 未排名，已标注）${activePositions.length ? ` · 位置筛选 ${esc(activePositions.join('/'))}` : ''}`
      : `${esc(board.rangeLabel)}：显示 ${visible.length}${hasMore ? ` / ${board.matched.length}（渐进渲染，滚动继续加载）` : ` / ${board.matched.length}`} 条 · 共 ${board.rankedTotal} 名核心库有效排名、${board.unrankedTotal} 名未排名${activePositions.length ? ` · 位置筛选 ${esc(activePositions.join('/'))}` : ''}${board.truncated && board.matched.length === limit ? '（当前为默认范围，可切换更大范围或搜索核心名单）' : ''}`;
    const coreScope = doc.coreScope && typeof doc.coreScope === 'object' ? doc.coreScope : null;
    const coreScopeNote =
      coreScope && coreScope.applied === true
        ? `<p class="center-source-note" data-core-scope="true">仅展示核心名单内球员：快照共 ${esc(String(coreScope.totalRows ?? '—'))} 条，核心名单外 ${esc(String(coreScope.excludedRows ?? 0))} 条不在浏览器加载（完整快照保留于后台按时点查询）。</p>`
        : '';
    const hiddenNote = targetHidden
      ? `<p class="center-recap-search-note" data-snake-hidden="true">目标签位 #${esc(String(targetPick))} 已被当前筛选隐藏，不将下一名视为实际签位。</p>`
      : showRedline
        ? `<p class="center-snapshot-redline-note" data-snake-line-note="true">红色虚线标记目标签位 #${esc(String(targetPick))}（第 ${snake.jump} 轮第 ${snake.slot} 顺位，仅在原排名升序且该行可见时显示）。</p>`
        : '';
    const metaBits = [
      `赛季 ${esc(String(header.season ?? '—'))}`,
      `联盟 ${esc(String(header.leagueId ?? '—'))}`,
      `选秀方式 ${esc(String(header.draftType ?? '—'))}`,
      `计分口径 ${esc(String(header.scoringProfile ?? '—'))}`,
      `快照 ${esc(String(doc.snapshotId ?? '—'))}`,
      `采集时点 ${esc(formatUtcWithOffset(header.capturedAtUTC))}`,
      `数据截至 ${esc(formatUtcWithOffset(header.sourceAsOf))}`,
    ];
    return (
      head +
      `<div class="center-recap-meta">${metaBits.map((bit) => `<span>${bit}</span>`).join('')}</div>` +
      snakeHtml +
      `<div class="center-snapshot-controls"><div class="center-range-pills" role="group" aria-label="展示排名范围">${pills}</div></div>` +
      `<div class="center-snapshot-controls"><div class="center-range-pills center-snapshot-pos" role="group" aria-label="位置筛选">` +
      `<button type="button" class="atlas-sub-pill center-snapshot-pos-pill" data-center-action="pos" data-center-pos="ALL" aria-pressed="${activePositions.length ? 'false' : 'true'}">全部位置</button>${posPills}</div></div>` +
      `<p class="center-recap-time" data-snapshot-summary="true">${summary}</p>` +
      coreScopeNote +
      hiddenNote +
      (hideNote
        ? `<p class="center-recap-search-note" data-market-gate="true">${esc(hideNote)}</p>`
        : '') +
      `<p class="center-source-note">缺失值显示 —，真实零显示 0；范围按原展示排名截取，不重新编号；多位置资格仅作筛选命中，全榜每名球员仅一行；未排名（未入榜）不会因搜索被套用排名；搜索仅覆盖当前允许展示的核心名单，未命中显示「${esc(CORE_NOT_LISTED_TEXT)}」。</p>` +
      `<div class="center-table-wrap center-snapshot-wrap" data-snapshot-wrap="true" data-total-rows="${board.matched.length}" data-rendered-rows="${visible.length}"><table class="center-table center-snapshot-table" aria-label="2027 选秀排名快照"><thead><tr>${headerCells}</tr></thead><tbody>${bodyRows || emptyRow}</tbody></table></div>` +
      (hasMore
        ? `<p class="center-recap-search-note" data-progressive-more="true">已渐进渲染前 ${visible.length} / ${board.matched.length} 行；继续向下滚动加载下一批，不增加分页。</p>`
        : '')
    );
  }

  function describeFollowEntries(list, model) {
    const meta = model.meta && typeof model.meta === 'object' ? model.meta : {};
    const lookup = model.lookup && typeof model.lookup === 'object' ? model.lookup : {};
    return (Array.isArray(list) ? list : []).map((key) => {
      if (followMod && typeof followMod.describeKey === 'function') {
        return followMod.describeKey(key, meta, lookup);
      }
      const known = lookup[key] || {};
      return {
        name: String(known.name || '未载入球员'),
        position: String(known.position || '—'),
      };
    });
  }

  function renderBaseDetail(model = {}) {
    const row = model.row;
    if (!row) return '';
    const followList = Array.isArray(model.followList) ? model.followList : [];
    const compareList = Array.isArray(model.compareList) ? model.compareList : [];
    const followed = followList.includes(row.playerKey);
    const compareKey = row.espnId ? `espn:${String(row.espnId).trim()}` : row.playerKey;
    const compared = compareList.includes(compareKey);
    const hasAtlas = row.status === 'atlas' && row.hasAtlas;
    const league = encodeURIComponent(String(model.league || ''));
    const atlasBlock = hasAtlas
      ? `<p class="center-base-detail-atlas"><a class="center-player-link" data-center-action="player" data-center-player-id="${esc(row.playerKey)}" href="./?league=${league}&player=${esc(encodeURIComponent(row.atlasId || row.playerKey))}">打开球员图鉴</a></p>`
      : '<p class="center-base-detail-noatlas" data-base-detail="no-atlas">暂无球员图鉴（不会发起图鉴请求）</p>';
    const fields = [
      ['位置', row.pos || '—'],
      ['球队', row.teamLabel || row.team || 'FA'],
      ['资料状态', row.statusLabel || '—'],
      ['赛季数据', hasAtlas ? '见图鉴' : '—（暂无图鉴）'],
      ['身份 ID', row.playerKey],
      ['ESPN ID', row.espnId || '—'],
      ['备注', row.note || '—'],
    ];
    const fieldMarkup = fields
      .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(String(value))}</dd></div>`)
      .join('');
    const notice = model.notice
      ? `<p class="center-base-detail-notice" role="status">${esc(model.notice)}</p>`
      : '';
    const compareLimit = followMod ? followMod.MAX_COMPARE : 4;
    const followNames = describeFollowEntries(followList, model)
      .map((item) => `${item.name}（${item.position}）`)
      .join('、');
    const compareNames = describeFollowEntries(compareList, model)
      .map((item) => `${item.name}（${item.position}）`)
      .join('、');
    return (
      `<div class="center-base-detail-card" data-base-detail-key="${esc(row.playerKey)}">` +
      `<div class="center-base-detail-head"><h3>${esc(row.name || '（未知球员）')}</h3>` +
      '<button type="button" class="button ghost" data-center-action="close-base-detail">关闭摘要</button></div>' +
      atlasBlock +
      `<dl class="center-base-detail-fields">${fieldMarkup}</dl>` +
      `<div class="center-base-detail-actions">` +
      `<button type="button" class="atlas-sub-pill" data-center-action="toggle-follow" data-base-key="${esc(row.playerKey)}" data-name="${esc(row.name || '')}" data-pos="${esc(row.pos || '')}" aria-pressed="${followed ? 'true' : 'false'}">${followed ? '取消关注' : '关注'}</button>` +
      `<button type="button" class="atlas-sub-pill" data-center-action="toggle-compare" data-base-key="${esc(compareKey)}" data-name="${esc(row.name || '')}" data-pos="${esc(row.pos || '')}" aria-pressed="${compared ? 'true' : 'false'}">${compared ? '移出对比' : '加入对比'}</button>` +
      (compareList.length
        ? '<button type="button" class="atlas-sub-pill" data-center-action="clear-compare">清空对比</button>'
        : '') +
      '</div>' +
      notice +
      `<p class="center-base-detail-lists" data-base-lists="follow">已关注 ${followList.length} 人${followList.length ? `：${esc(followNames)}` : ''}</p>` +
      `<p class="center-base-detail-lists" data-base-lists="compare">对比中 ${compareList.length}/${compareLimit} 人${compareList.length ? `：${esc(compareNames)}` : ''}</p>` +
      '<p class="center-source-note">基础摘要仅展示身份资料；缺失数字显示 —，真实零显示 0。</p>' +
      '</div>'
    );
  }

  function makeError(code, message, status) {
    const err = new Error(message || code);
    err.code = code;
    if (status != null) err.status = status;
    return err;
  }

  function buildDraftUrl(baseUrl, params) {
    const entries = Object.entries(params || {}).filter(
      ([, value]) => value !== null && value !== undefined && String(value).trim() !== ''
    );
    if (!entries.length) return baseUrl;
    const sep = baseUrl.includes('?') ? '&' : '?';
    const query = entries
      .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
      .join('&');
    return `${baseUrl}${sep}${query}`;
  }

  function createDraftStore(options = {}) {
    const recapUrl = options.recapUrl || RECAP_URL;
    const snapshotUrl = options.snapshotUrl || SNAPSHOT_URL;
    const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : 8000;
    const fetchImpl =
      typeof options.fetchImpl === 'function'
        ? options.fetchImpl
        : typeof root.fetch === 'function'
          ? root.fetch.bind(root)
          : null;
    const controllers = { recap: null, snapshot: null };

    function makeController() {
      const Ctor =
        typeof root.AbortController === 'function'
          ? root.AbortController
          : typeof AbortController === 'function'
            ? AbortController
            : null;
      return Ctor ? new Ctor() : null;
    }

    function cancel(kind) {
      const keys = kind ? [kind] : Object.keys(controllers);
      for (const key of keys) {
        const controller = controllers[key];
        if (controller && typeof controller.abort === 'function') {
          try {
            controller.abort();
          } catch (_err) {
            /* ignore */
          }
        }
        if (controllers[key] === controller) controllers[key] = null;
      }
    }

    async function fetchJson(url, kind) {
      if (!fetchImpl) throw makeError('unavailable', '当前环境不支持 fetch');
      cancel(kind);
      const controller = makeController();
      controllers[kind] = controller;
      let timer = null;
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => {
          try {
            if (controller && typeof controller.abort === 'function') controller.abort();
          } catch (_err) {
            /* ignore */
          }
          reject(makeError('timeout', '请求超时，请重试'));
        }, timeoutMs);
      });
      try {
        const resp = await Promise.race([
          Promise.resolve().then(() =>
            fetchImpl(url, {
              cache: 'no-cache',
              signal: controller ? controller.signal : undefined,
            })
          ),
          timeout,
        ]);
        if (!resp || !resp.ok) {
          const status = resp && resp.status != null ? resp.status : 0;
          const message =
            status === 404
              ? '接口不存在（HTTP 404）'
              : status >= 500
                ? `服务暂不可用（HTTP ${status}）`
                : `请求失败（HTTP ${status || '—'}）`;
          throw makeError(
            status === 404 ? 'route_missing' : status >= 500 ? 'server' : 'http',
            message,
            status
          );
        }
        const readBody =
          typeof resp.text === 'function'
            ? () => resp.text()
            : typeof resp.json === 'function'
              ? () => resp.json().then((value) => JSON.stringify(value))
              : null;
        if (!readBody) throw makeError('format', '响应缺少正文');
        const text = await Promise.race([readBody(), timeout]);
        try {
          return typeof text === 'string' ? JSON.parse(String(text)) : text;
        } catch (_err) {
          throw makeError('format', '返回内容不是有效 JSON');
        }
      } catch (err) {
        if (err && (err.name === 'AbortError' || (err.code && err.code !== 'timeout'))) {
          if (err.name === 'AbortError') throw makeError('aborted', '请求已取消');
          throw err;
        }
        if (err && err.code) throw err;
        throw makeError('network', '网络请求失败，请检查连接后重试');
      } finally {
        if (timer) clearTimeout(timer);
        if (controllers[kind] === controller) controllers[kind] = null;
      }
    }

    async function loadRecap(params = {}) {
      const league = String(params.league || 'elite').trim() || 'elite';
      const url = buildDraftUrl(recapUrl, { league, q: params.query });
      const doc = await fetchJson(url, 'recap');
      if (!validateRecapDoc(doc)) throw makeError('schema', '选秀复盘数据结构不符合约定');
      return doc;
    }

    async function loadSnapshot(params = {}) {
      const league = String(params.league || 'elite').trim() || 'elite';
      const url = buildDraftUrl(snapshotUrl, {
        league,
        source: params.source,
        scoring: params.scoring,
      });
      const doc = await fetchJson(url, 'snapshot');
      if (!validateSnapshotQuery(doc)) throw makeError('schema', '选秀快照数据结构不符合约定');
      return doc;
    }

    return { loadRecap, loadSnapshot, cancel };
  }

  const api = {
    RECAP_URL,
    SNAPSHOT_URL,
    RECAP_SCHEMA,
    SNAPSHOT_QUERY_SCHEMA,
    LEAGUE_TABS,
    SNAPSHOT_EMPTY_TEXT,
    RECAP_EMPTY_TEXT,
    SNAPSHOT_POS_FILTERS,
    DEFAULT_SNAKE,
    normalizeText,
    queryTokens,
    tokensMatch,
    displayNumber,
    formatNumber,
    moneyText,
    formatUtcWithOffset,
    validateRecapDoc,
    validateSnapshotQuery,
    snakeAllowedFor,
    normalizeSnakeSettings,
    snakePick,
    snakePicks,
    buildRecapView,
    renderRecapPanel,
    renderRecapDetail,
    marketAvailability,
    renderSnapshotPanel,
    renderBaseDetail,
    describeFollowEntries,
    createDraftStore,
    buildDraftUrl,
    makeError,
  };
  root.JFFLAtlasCenterRecap = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
