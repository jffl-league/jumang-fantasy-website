/* JFFL Player Data Center · WB-07/WB-08 信息自选、自定义视图与逐周指标（2026 单赛季，纯计算 + 版本化存储 + HTML 渲染）。 */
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
  const compareMod =
    root.JFFLAtlasCenterCompare ||
    (typeof require === 'function' ? require('./center-compare.js') : null);
  const weeklyMod =
    root.JFFLAtlasCenterWeekly ||
    (typeof require === 'function' ? require('./center-weekly.js') : null);

  // 存储格式保持 v1（回退到 WB-07-R2 时仍可读取自定义配置，未知周分字段由旧版 cleanCols 跳过）。
  const STORAGE_KEY = 'jfflCenterViews.v1';
  const STORAGE_VERSION = 1;
  const SEASON = 2026;
  const MAX_NAME_LEN = 24;
  const DEFAULT_VIEW_ID = 'general';
  const SEASON_VIEW_ID = 'season';
  const STABILITY_VIEW_ID = 'stability';
  const BOOM_VIEW_ID = 'boom';
  const TREND_VIEW_ID = 'trend';

  const FIELD_GROUPS = [
    { id: 'basic', label: '基本信息与赛季汇总' },
    { id: 'stability', label: '得分稳定性' },
    { id: 'boom', label: '爆发力' },
    { id: 'trend', label: '得分趋势' },
  ];

  const FIXED_COLS = [
    { id: 'rank', label: '排名' },
    { id: 'name', label: '球员' },
    { id: 'pos', label: '位置' },
  ];
  const FIXED_COL_IDS = FIXED_COLS.map((c) => c.id);
  const FIXED_LOCKED_REASON = '固定身份列（排名 · 球员 · 位置）不可删除，仅可调整右侧动态字段。';

  // 类型覆盖计数(count)、得分(score)、名次(rank)、周次(week)、轮次(round)与球队(text)。
  const FIELDS = [
    {
      id: 'team',
      label: '球队',
      short: '球队',
      type: 'text',
      typeLabel: '身份',
      unit: '—',
      defaultDir: 'asc',
      sortKey: 'team',
      requiresBoard: false,
      years: [SEASON],
    },
    {
      id: 'pr',
      label: '选秀位置排名',
      short: '选秀位置',
      type: 'rank',
      typeLabel: '名次',
      unit: '名',
      defaultDir: 'asc',
      sortKey: 'pr',
      requiresBoard: true,
      years: [SEASON],
    },
    {
      id: 'round',
      label: '参考轮次',
      short: '参考轮次',
      type: 'round',
      typeLabel: '轮次',
      unit: '轮',
      defaultDir: 'asc',
      sortKey: 'round',
      requiresBoard: true,
      years: [SEASON],
    },
    {
      id: 'bye',
      label: '轮空周',
      short: '轮空',
      type: 'week',
      typeLabel: '周次',
      unit: '周',
      defaultDir: 'asc',
      sortKey: 'bye',
      requiresBoard: false,
      years: [SEASON],
    },
    {
      id: 'pts',
      label: '赛季总分',
      short: '总分',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'total',
      requiresBoard: false,
      years: [SEASON],
    },
    {
      id: 'avg',
      label: '场均得分',
      short: '场均',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'avg',
      requiresBoard: false,
      years: [SEASON],
    },
    {
      id: 'games',
      label: '出场数',
      short: '出场',
      type: 'count',
      typeLabel: '计数',
      unit: '场',
      defaultDir: 'desc',
      sortKey: 'games',
      requiresBoard: false,
      years: [SEASON],
    },
    {
      id: 'sr',
      label: '位置得分排名',
      short: '得分排名',
      type: 'rank',
      typeLabel: '名次',
      unit: '名',
      defaultDir: 'asc',
      sortKey: 'posRank',
      requiresBoard: false,
      years: [SEASON],
    },
    // ===== WB-08：得分稳定性（每项首列均为有效场次 n） =====
    {
      id: 'wGames',
      label: '有效场次',
      short: '场次',
      type: 'count',
      typeLabel: '计数',
      unit: '场',
      defaultDir: 'desc',
      sortKey: 'wGames',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wAvg',
      label: '场均得分',
      short: '周均',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wAvg',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wMedian',
      label: '中位数',
      short: '中位',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wMedian',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wStd',
      label: '总体标准差',
      short: '标准差',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'asc',
      sortKey: 'wStd',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wP25',
      label: 'P25',
      short: 'P25',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wP25',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wHitRate',
      label: '达标率',
      short: '达标率',
      type: 'pct',
      typeLabel: '比例',
      unit: '%',
      defaultDir: 'desc',
      sortKey: 'wHitRate',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wLowRate',
      label: '低迷率',
      short: '低迷率',
      type: 'pct',
      typeLabel: '比例',
      unit: '%',
      defaultDir: 'asc',
      sortKey: 'wLowRate',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    {
      id: 'wStreak',
      label: '连续达标场数',
      short: '连续达标',
      type: 'count',
      typeLabel: '计数',
      unit: '场',
      defaultDir: 'desc',
      sortKey: 'wStreak',
      requiresBoard: false,
      years: [SEASON],
      group: 'stability',
      weekly: true,
    },
    // ===== WB-08：爆发力 =====
    {
      id: 'wMax',
      label: '单场最高',
      short: '最高',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wMax',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wP75',
      label: 'P75',
      short: 'P75',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wP75',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wP90',
      label: 'P90',
      short: 'P90',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wP90',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wBoomRate',
      label: '爆发率',
      short: '爆发率',
      type: 'pct',
      typeLabel: '比例',
      unit: '%',
      defaultDir: 'desc',
      sortKey: 'wBoomRate',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wTop5',
      label: '位置前五次数',
      short: '前五',
      type: 'count',
      typeLabel: '计数',
      unit: '次',
      defaultDir: 'desc',
      sortKey: 'wTop5',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wTop10',
      label: '位置前十次数',
      short: '前十',
      type: 'count',
      typeLabel: '计数',
      unit: '次',
      defaultDir: 'desc',
      sortKey: 'wTop10',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    {
      id: 'wBest3',
      label: '最佳三场均分',
      short: '最佳三场',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wBest3',
      requiresBoard: false,
      years: [SEASON],
      group: 'boom',
      weekly: true,
    },
    // ===== WB-08：得分趋势 =====
    {
      id: 'wLast',
      label: '最近一场',
      short: '最近',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wLast',
      requiresBoard: false,
      years: [SEASON],
      group: 'trend',
      weekly: true,
    },
    {
      id: 'wLast3',
      label: '近三场均分',
      short: '近三',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wLast3',
      requiresBoard: false,
      years: [SEASON],
      group: 'trend',
      weekly: true,
    },
    {
      id: 'wLast5',
      label: '近五场均分',
      short: '近五',
      type: 'score',
      typeLabel: '得分',
      unit: '分',
      defaultDir: 'desc',
      sortKey: 'wLast5',
      requiresBoard: false,
      years: [SEASON],
      group: 'trend',
      weekly: true,
    },
    {
      id: 'wDelta5',
      label: '近五场变化',
      short: '近五变化',
      type: 'change',
      typeLabel: '变化',
      unit: '%',
      defaultDir: 'desc',
      sortKey: 'wDelta5',
      requiresBoard: false,
      years: [SEASON],
      group: 'trend',
      weekly: true,
    },
    {
      id: 'wSpark',
      label: '逐周走势',
      short: '折线',
      type: 'spark',
      typeLabel: '图形',
      unit: '—',
      defaultDir: 'desc',
      sortKey: 'wSpark',
      requiresBoard: false,
      years: [SEASON],
      group: 'trend',
      weekly: true,
      spark: true,
      sortable: false,
    },
    {
      id: 'draftDelta',
      label: '较选秀排名',
      short: '较选秀排名',
      type: 'change',
      typeLabel: '变化',
      unit: '位',
      defaultDir: 'desc',
      sortKey: 'draftDelta',
      requiresBoard: true,
      sortable: false,
      years: [SEASON],
    },
  ];

  const sources = {
    pass: ['传球分', '#88afff'],
    rush: ['冲球分', '#77d7ba'],
    catch: ['接球分', '#ffd180'],
    td: ['达阵分', '#da9bef'],
    tackle: ['擒抱分', '#72cbe5'],
    sack: ['擒杀分', '#ff9b58'],
    pd: ['破坏传球分', '#aaa2ff'],
    event: ['特殊事件分', '#f27c9b'],
    ret: ['回攻码数分', '#add773'],
    tier: ['防守档位分', '#c6d5e5'],
    kick: ['踢球分', '#f1e98c'],
  };
  const metrics = {
    krYds: '开球回攻码',
    prYds: '弃踢回攻码',
    attempts: '传球次数',
    pass_yards: '传球码数',
    pass_td: '传球达阵',
    pass_int: '被抄截',
    sacked: '被擒杀',
    carries: '冲球次数',
    rush_yards: '冲球码数',
    rush_td: '冲球达阵',
    targets: '目标次数',
    receptions: '接球次数',
    rec_yards: '接球码数',
    rec_td: '接球达阵',
    solo_tackles: '单人擒抱',
    assisted_tackles: '协助擒抱',
    tfl: '损失码擒抱',
    sacks: '擒杀',
    qb_hits: '撞击四分卫',
    passes_defended: '破坏传球',
    def_int: '抄截',
    forced_fumble: '制造掉球',
    fumble_rec: '掉球回收',
    fg_made: '射门命中',
    fg_att: '射门尝试',
    pat_made: '附加分命中',
    pat_att: '附加分尝试',
  };
  const defense = [
    'solo_tackles',
    'assisted_tackles',
    'tfl',
    'sacks',
    'qb_hits',
    'passes_defended',
    'def_int',
    'forced_fumble',
    'fumble_rec',
  ];
  const receiver = [
    'targets',
    'receptions',
    'rec_yards',
    'rec_td',
    'carries',
    'rush_yards',
    'rush_td',
  ];
  const specialist = {
    QB: ['attempts', 'pass_yards', 'pass_td', 'pass_int', 'sacked', 'rush_yards', 'rush_td'],
    RB: ['carries', 'rush_yards', 'rush_td', 'targets', 'receptions', 'rec_yards', 'rec_td'],
    WR: receiver,
    TE: receiver,
    LB: defense,
    DL: defense,
    DB: defense,
    DST: ['sacks', 'def_int', 'forced_fumble', 'fumble_rec', 'krYds', 'prYds'],
    K: ['fg_att', 'fg_made', 'pat_att', 'pat_made'],
  };
  const breakdown = ['net', 'stack', 'pass', 'rush', 'catch', 'td', 'defense', 'kick', 'loss'];
  const mixed = ['wGames', 'net', 'highlights'];
  function analysisLayout(id, pos, expanded) {
    if (id === 'specialist')
      return { cols: specialist[pos] ? ['wGames', ...specialist[pos]] : mixed };
    const extra =
      pos === 'QB'
        ? ['catch', 'defense']
        : ['RB', 'WR', 'TE'].includes(pos)
          ? ['pass', 'defense']
          : ['DL', 'LB', 'DB', 'DST'].includes(pos)
            ? ['td']
            : [];
    const main =
      pos === 'QB'
        ? ['pass', 'rush', 'td']
        : ['RB', 'WR', 'TE'].includes(pos)
          ? ['rush', 'catch', 'td']
          : pos === 'DST'
            ? ['sack', 'pd', 'event', 'ret', 'tier']
            : ['tackle', 'sack', 'pd', 'event'];
    return {
      cols: extra.length
        ? ['net', 'stack', ...main, ...(expanded ? extra : []), 'loss']
        : breakdown,
      extra,
    };
  }
  const labels = {
    net: '赛季总分',
    stack: '正分构成',
    defense: '防守小计',
    loss: '扣分',
    tier: '防守档位分',
    highlights: '位置专项 · 赛季累计',
    ...metrics,
  };
  for (const [key, item] of Object.entries(sources)) labels[key] = item[0];
  for (const [id, label] of Object.entries(labels)) {
    const graphic = ['stack', 'highlights'].includes(id);
    FIELDS.push({
      id,
      label,
      short: label,
      type: graphic ? 'spark' : metrics[id] ? 'count' : 'score',
      typeLabel: graphic ? '图形' : metrics[id] ? '专项' : '构成',
      unit: graphic ? '图' : metrics[id] ? (id.includes('yards') ? '码' : '次') : '分',
      defaultDir: 'desc',
      sortKey: 'analysis_' + id,
      requiresBoard: false,
      years: [SEASON],
      weekly: true,
      analysis: true,
      spark: graphic,
      sortable: !graphic,
    });
  }
  function analysisValue(id, record) {
    const missing = { value: null, text: '—', hint: '没有可用明细', blocked: false };
    if (!record) return missing;
    if (id === 'highlights' || metrics[id]) {
      const keys = specialist[record.pos] || [];
      const stats = record.special;
      if (!stats) return missing;
      if (id === 'highlights') {
        const items = keys
          .filter((k) => Number.isFinite(stats[k]))
          .map((k) => [metrics[k], stats[k]]);
        if (!items.length) return missing;
        return {
          ...missing,
          hint: '图鉴赛季累计',
          html:
            '<span class="special-items">' +
            items.map(([label, n]) => '<span>' + label + ' <b>' + n + '</b></span>').join('') +
            '</span>',
        };
      }
      return keys.includes(id) && Number.isFinite(stats[id])
        ? { text: String(stats[id]), value: stats[id], hint: '图鉴赛季累计', blocked: false }
        : missing;
    }
    const parts = record.parts;
    if (!parts || (id === 'tier' && record.pos !== 'DST')) return missing;
    if (id === 'stack') {
      const keys = Object.keys(sources).filter((k) => parts[k] > 0);
      const sum = keys.reduce((a, k) => a + parts[k], 0);
      if (!sum) return { ...missing, hint: '无正分' };
      const title = keys
        .map(
          (k) =>
            sources[k][0] +
            ' ' +
            parts[k].toFixed(2) +
            ' · ' +
            ((parts[k] * 100) / sum).toFixed(1) +
            '%'
        )
        .join(' / ');
      const bar = keys
        .map(
          (k) =>
            '<i style="width:' + (parts[k] * 100) / sum + '%;background:' + sources[k][1] + '"></i>'
        )
        .join('');
      return {
        ...missing,
        hint: title,
        html:
          '<details class="parts-detail"><summary aria-label="' +
          title +
          '"><span class="parts-bar">' +
          bar +
          '</span></summary><span>' +
          title +
          '</span></details>',
      };
    }
    const value =
      id === 'net'
        ? record.validPoints.reduce((a, n) => a + n, 0)
        : id === 'defense'
          ? ['tackle', 'sack', 'pd', 'event', 'ret'].reduce((a, k) => a + (parts[k] || 0), 0)
          : parts[id] || 0;
    return {
      value,
      text: value.toFixed(2),
      blocked: false,
      hint: id === 'defense' ? '含擒抱、擒杀、破坏传球、特殊事件和回攻，不含达阵' : '',
    };
  }
  function analysisCaption(id, pos, expanded) {
    if (id === 'specialist' && pos === 'DST') return '';
    if (id === 'specialist')
      return '<div class="analysis-key">图鉴赛季累计 · 选择单一位置可按专项指标排序 · 未提供的统计显示 —</div>';
    const { extra } = analysisLayout(id, pos, expanded);
    const toggle = extra.length
      ? '<button type="button" data-center-action="parts-fold" aria-expanded="' +
        expanded +
        '">' +
        (expanded ? '◀ 收起' : '▶ 展开') +
        ' ' +
        extra.map((k) => labels[k]).join('、') +
        '</button>'
      : '';
    return (
      '<div class="analysis-key">' +
      toggle +
      Object.values(sources)
        .map(([name, color]) => '<span style="color:' + color + '">● ' + name + '</span>')
        .join('') +
      '<span>点色条看明细 · 扣分另列</span></div>'
    );
  }

  const decisionViews = [
    {
      id: 'value',
      name: '选秀价值',
      cols: ['adp13', 'pr', 'scoreRank26', 'draftGap', 'vorp', 'nearPick', 'pickGap'],
    },
    {
      id: 'health',
      name: '健康风险',
      cols: ['wGames', 'missed', 'attend', 'risk', 'status13', 'bye'],
    },
    {
      id: 'schedule',
      name: '赛程分析',
      cols: ['ease', 'early', 'post', 'allowed', 'good', 'hard', 'strip'],
    },
  ];
  const decisionLabels = {
    adp13: 'W13 ADP',
    scoreRank26: '得分位次',
    draftGap: '位次差',
    vorp: 'VORP',
    nearPick: '最近签位',
    pickGap: '签位差',
    missed: '未出场',
    attend: '出勤率',
    risk: '出勤风险',
    status13: 'W13 状态',
    ease: '全年难度',
    early: '前四周',
    post: 'W15–17',
    allowed: '对手场均',
    good: '有利场',
    hard: '困难场',
    strip: '逐周对阵',
  };
  for (const [id, label] of Object.entries(decisionLabels)) {
    const graphic = id === 'strip';
    FIELDS.push({
      id,
      label,
      short: label,
      type: graphic ? 'spark' : 'score',
      typeLabel: '决策',
      unit: ['allowed', 'vorp'].includes(id)
        ? '分'
        : id === 'attend'
          ? '%'
          : ['missed', 'good', 'hard'].includes(id)
            ? '场'
            : id === 'risk' || id === 'status13'
              ? '状态'
              : graphic
                ? '周'
                : '位',
      defaultDir: [
        'adp13',
        'scoreRank26',
        'nearPick',
        'missed',
        'risk',
        'hard',
        'ease',
        'early',
        'post',
      ].includes(id)
        ? 'asc'
        : 'desc',
      sortKey: 'd_' + id,
      requiresBoard: ['draftGap', 'nearPick', 'pickGap'].includes(id),
      years: [SEASON],
      weekly: true,
      decision: true,
      spark: graphic,
      sortable: !graphic,
    });
  }
  const decisions = new WeakMap();
  const codeOf = (t) => ({ LA: 'LAR', WAS: 'WSH' })[t] || t;
  function prepareDecision(doc) {
    if (decisions.has(doc)) return decisions.get(doc);
    const schedules = doc.decision?.schedule || {},
      pools = {},
      sums = {},
      result = new Map();
    const records = Object.values(doc.byKey || {});
    const weeks = doc.settledWeeks || [];
    for (const r of records) {
      const pos = r.pos;
      if (!r.validPoints?.length) continue;
      const total = Number(r.validPoints.reduce((a, b) => a + b, 0).toFixed(2));
      (pools[pos] ||= []).push(total);
      result.set(r, { total });
      const groups = (sums[pos] ||= {});
      for (const e of r.entries || []) {
        if (!e.valid || !weeks.includes(e.week)) continue;
        const team = codeOf(e.team || r.team);
        const opp = codeOf(e.opp) || schedules[team]?.[e.week - 1]?.replace('@', '');
        if (!schedules[opp]) continue;
        const bucket = (groups[opp] ||= new Map());
        bucket.set(e.week, (bucket.get(e.week) || 0) + e.pts);
      }
    }
    const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
    const ranks = {};
    for (const [pos, pool] of Object.entries(pools)) {
      pool.sort((a, b) => b - a);
      const vals = Object.entries(sums[pos]).map(([t, m]) => [t, mean([...m.values()])]);
      ranks[pos] = {};
      for (const [t, v] of vals)
        ranks[pos][t] = {
          v,
          rank:
            vals.length === 32
              ? 1 +
                vals.filter((x) => x[1] > v).length +
                (vals.filter((x) => x[1] === v).length - 1) / 2
              : null,
        };
    }
    for (const [r, x] of result) {
      const pool = pools[r.pos];
      x.pool = pool;
      x.scoreRank26 = pool.indexOf(x.total) + 1;
      const [adp, status] = doc.decision?.archive?.[r.espnId] || [];
      x.adp13 = Number.isFinite(adp) && adp > 0 ? adp : null;
      x.status13 = {
        ACTIVE: '可用',
        QUESTIONABLE: '出战成疑',
        OUT: '缺阵',
        INJURY_RESERVE: '伤病储备',
      }[status];
      const schedule = schedules[codeOf(r.team)];
      if (!schedule) continue;
      const played = weeks.filter((w) => schedule[w - 1] && schedule[w - 1] !== 'BYE').length;
      const n = r.validPoints.length;
      if (
        r.pos !== 'DST' &&
        played >= n &&
        n > 0 &&
        !r.entries.some((e) => e.status === 'conflict')
      ) {
        x.missed = played - n;
        x.attend = n / played;
        x.risk = x.missed <= 1 ? 0 : x.missed <= 4 ? 1 : 2;
      }
      x.calendar = schedule.map((opp, i) => ({
        opp,
        w: i + 1,
        ...ranks[r.pos]?.[opp.replace('@', '')],
      }));
      const games = x.calendar.filter((a) => a.opp !== 'BYE');
      if (games.length === 17 && games.every((a) => Number.isFinite(a.rank))) {
        x.ease = mean(games.map((a) => a.rank));
        x.early = mean(games.filter((a) => a.w <= 4).map((a) => a.rank));
        x.post = mean(games.filter((a) => a.w >= 15 && a.w <= 17).map((a) => a.rank));
        x.allowed = mean(games.map((a) => a.v));
        x.good = games.filter((a) => a.rank <= 8).length;
        x.hard = games.filter((a) => a.rank >= 25).length;
      }
    }
    decisions.set(doc, result);
    return result;
  }
  function decisionValue(id, ctx, profile, options) {
    const empty = { value: null, text: '—', blocked: false, hint: '缺少有效记录或样本不足' };
    if (!ctx.doc?.ok || !ctx.record) return empty;
    const x = prepareDecision(ctx.doc).get(ctx.record);
    if (!x) return empty;
    let val = x[id],
      hint = '';
    const { teams = 16, slot = 10, rounds = 21 } = options.snake || {};
    const k = profile.boardK;
    if (id === 'vorp') {
      const index = teams * (['RB', 'WR', 'LB', 'DB'].includes(ctx.record.pos) ? 2 : 1);
      hint = '本赛季总分减去同位置第 ' + (index + 1) + ' 名总分，不含 FLEX';
      val = x.pool.length > index ? x.total - x.pool[index] : null;
    }
    if (id === 'draftGap') {
      const pr = draftPosRankSortValue(profile);
      val = pr == null ? null : pr - x.scoreRank26;
      hint = '选秀位置排名 − 当前得分位置排名';
    }
    if (id === 'pickGap' || id === 'nearPick') {
      if (!Number.isInteger(k) || k < 1) return empty;
      let pick = slot;
      for (let i = 1; i <= rounds; i++) {
        const p = (i - 1) * teams + (i % 2 ? slot : teams + 1 - slot);
        if (Math.abs(p - k) < Math.abs(pick - k)) pick = p;
      }
      val = id === 'pickGap' ? pick - k : pick;
      hint = '最近个人签位 − 选秀总榜排名，等距取较早签位';
    }
    if (id === 'strip' && x.calendar) {
      const html = x.calendar
        .map(({ opp, w, rank, v }) => {
          const label =
            'W' +
            w +
            ' · ' +
            (opp === 'BYE'
              ? '轮空'
              : (opp.startsWith('@') ? '客场 ' : '主场 ') +
                opp.replace('@', '') +
                (rank == null
                  ? ' · 无评级'
                  : ' · 允许 ' + v.toFixed(2) + ' 分 · 难度 ' + rank + '/32'));
          return (
            '<button type="button" data-center-action="fixture" title="' +
            esc(label) +
            '" aria-label="' +
            esc(label) +
            '" class="fixture ' +
            (opp === 'BYE'
              ? 'off'
              : rank == null
                ? 'na'
                : rank <= 8
                  ? 'easy'
                  : rank >= 25
                    ? 'hard'
                    : 'neutral') +
            '">' +
            w +
            '</button>'
          );
        })
        .join('');
      return {
        ...empty,
        hint: '选择周次查看对阵',
        html:
          '<div class="fixtures">' +
          html +
          '</div><output class="fixture-info" aria-live="polite"></output>',
      };
    }
    if (val == null) return empty;
    let text = String(val);
    if (id === 'risk') text = ['低', '中', '高'][val];
    if (id === 'attend') text = (val * 100).toFixed(1) + '%';
    if (['adp13', 'allowed', 'early', 'post', 'ease', 'vorp'].includes(id)) text = val.toFixed(2);
    if (['vorp', 'draftGap', 'pickGap'].includes(id) && val > 0) text = '+' + text;
    if (id === 'nearPick') text = '#' + val;
    if (id === 'adp13' || id === 'status13') hint = 'ESPN 2026 W13 历史快照';
    return { text, value: val, blocked: false, hint };
  }
  const FIELD_MAP = Object.fromEntries(FIELDS.map((f) => [f.id, f]));
  const FIELD_IDS = FIELDS.map((f) => f.id);

  const STABILITY_COLS = [
    'wGames',
    'wAvg',
    'wMedian',
    'wStd',
    'wP25',
    'wHitRate',
    'wLowRate',
    'wStreak',
  ];
  const BOOM_COLS = ['wGames', 'wMax', 'wP75', 'wP90', 'wBoomRate', 'wTop5', 'wTop10', 'wBest3'];
  const TREND_COLS = ['wGames', 'wAvg', 'wLast', 'wLast3', 'wLast5', 'wDelta5', 'wSpark'];

  const BUILTIN_VIEWS = [
    { id: DEFAULT_VIEW_ID, name: '综合信息', cols: ['team', 'pr', 'round', 'bye'] },
    { id: SEASON_VIEW_ID, name: '赛季得分', cols: ['team', 'pts', 'avg', 'games', 'sr'] },
    { id: STABILITY_VIEW_ID, name: '得分稳定性', cols: STABILITY_COLS.slice() },
    { id: BOOM_VIEW_ID, name: '爆发力', cols: BOOM_COLS.slice() },
    { id: TREND_VIEW_ID, name: '得分趋势', cols: TREND_COLS.slice() },
    { id: 'breakdown', name: '得分构成', cols: breakdown },
    { id: 'specialist', name: '位置专项', cols: mixed },
    ...decisionViews,
  ];
  const BUILTIN_VIEW_IDS = BUILTIN_VIEWS.map((v) => v.id);

  function isBuiltinViewId(id) {
    return BUILTIN_VIEW_IDS.includes(String(id || ''));
  }

  function isPlainObject(v) {
    return Boolean(v) && typeof v === 'object' && !Array.isArray(v);
  }

  function cleanCols(cols) {
    const out = [];
    const skipped = [];
    for (const raw of Array.isArray(cols) ? cols : []) {
      const id = String(raw ?? '').trim();
      if (FIELD_MAP[id]) {
        if (!out.includes(id)) out.push(id);
      } else if (id && !skipped.includes(id)) {
        skipped.push(id);
      }
    }
    return { cols: out, skipped };
  }

  function findBuiltinView(id) {
    return BUILTIN_VIEWS.find((v) => v.id === id) || null;
  }

  function getViewById(items, id) {
    const builtin = findBuiltinView(id);
    if (builtin) return { ...builtin, cols: builtin.cols.slice(), builtin: true };
    const custom = (Array.isArray(items) ? items : []).find((v) => v.id === id);
    return custom
      ? { id: custom.id, name: custom.name, cols: custom.cols.slice(), builtin: false }
      : null;
  }

  function validateName(name, items, excludeId) {
    const cleanName = String(name ?? '').trim();
    if (!cleanName) return { ok: false, error: '视图名称不能为空，请输入名称后再保存。' };
    if (cleanName.length > MAX_NAME_LEN) {
      return { ok: false, error: `视图名称不能超过 ${MAX_NAME_LEN} 个字符。` };
    }
    for (const b of BUILTIN_VIEWS) {
      if (b.name === cleanName) {
        return { ok: false, error: `名称「${cleanName}」与内置视图重名，请换一个名称。` };
      }
    }
    for (const item of Array.isArray(items) ? items : []) {
      if (item.id !== excludeId && String(item.name || '').trim() === cleanName) {
        return { ok: false, error: `已存在同名自定义视图「${cleanName}」，请换一个名称。` };
      }
    }
    return { ok: true, name: cleanName };
  }

  function validateDraft(draft, state) {
    if (!isPlainObject(draft)) return { ok: false, error: '视图草稿格式无效，请重新编辑。' };
    const excludeId = draft.saveAs ? null : draft.editId || null;
    const nameCheck = validateName(draft.name, state?.items, excludeId);
    if (!nameCheck.ok) return nameCheck;
    const { cols, skipped } = cleanCols(draft.cols);
    if (!cols.length) {
      return {
        ok: false,
        error:
          '至少需要保留 1 个动态字段；固定身份列（排名、球员、位置）不计入动态字段，也不能删除。',
      };
    }
    return { ok: true, name: nameCheck.name, cols, skipped };
  }

  function fixedColLockReason(colId) {
    if (colId && FIXED_COL_IDS.includes(colId)) return FIXED_LOCKED_REASON;
    return FIXED_LOCKED_REASON;
  }

  function isFieldBlocked(fieldId, boardAllowed) {
    const field = FIELD_MAP[fieldId];
    return Boolean(field && field.requiresBoard && !boardAllowed);
  }

  /** 字段是否可排序：图形字段（周分折线）与门禁字段不提供排序。 */
  function isFieldSortable(fieldId, boardAllowed) {
    const field = FIELD_MAP[fieldId];
    if (!field || field.spark || field.sortable === false) return false;
    return !isFieldBlocked(fieldId, boardAllowed);
  }

  function defaultDirForField(fieldId) {
    return FIELD_MAP[fieldId] ? FIELD_MAP[fieldId].defaultDir : 'asc';
  }

  /** 切换视图：原排序列在新视图中仍可见且未禁用时保留键与方向；否则按范围回退。 */
  function resolveSortAfterViewChange(options = {}) {
    const scope = String(options.scope || '');
    const prevKey = options.prevSortKey;
    const prevDir = options.prevSortDir === 'desc' ? 'desc' : 'asc';
    const visible = Array.isArray(options.visibleSortKeys) ? options.visibleSortKeys : [];
    if (prevKey && visible.includes(prevKey)) {
      return { key: prevKey, dir: prevDir, kept: true };
    }
    if (scope === 'board') return { key: 'rank', dir: 'asc', kept: false };
    const def = options.defaultSort || { key: 'rank', dir: 'asc' };
    return { key: def.key, dir: def.dir === 'desc' ? 'desc' : 'asc', kept: false };
  }

  /** 位置得分排名：按同位置有效总分降序，名次 = 严格更高人数 + 1（保留并列）。 */
  function computeSeasonPosRanks(rows) {
    const groups = new Map();
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!row || !row.id || !Number.isFinite(row.total)) continue;
      const pos = String(row.pos || '—');
      if (!groups.has(pos)) groups.set(pos, []);
      groups.get(pos).push(row);
    }
    const out = {};
    for (const list of groups.values()) {
      const sorted = list.slice().sort((a, b) => b.total - a.total);
      let prevTotal = null;
      let prevRank = 0;
      sorted.forEach((r, index) => {
        if (prevTotal === null || Math.abs(r.total - prevTotal) > 1e-9) {
          prevRank = index + 1;
          prevTotal = r.total;
        }
        out[r.id] = prevRank;
      });
    }
    return out;
  }

  function avgOf(total, games) {
    if (!Number.isFinite(total) || !Number.isFinite(games) || games <= 0) return null;
    const v = total / games;
    return Number.isFinite(v) ? v : null;
  }

  function posCodeList(profile) {
    const raw = [profile?.pos, ...(Array.isArray(profile?.positions) ? profile.positions : [])];
    const order = [...raw, 'QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K', 'D/ST'];
    const seen = [];
    for (const item of order) {
      const code = String(item || '')
        .trim()
        .toUpperCase();
      if (code && !seen.includes(code)) seen.push(code);
    }
    return seen;
  }

  function draftPosRankText(profile) {
    const map = profile?.boardPosRanks;
    if (!map || typeof map !== 'object') return '—';
    const parts = [];
    for (const code of posCodeList(profile)) {
      if (Number.isInteger(map[code]) && map[code] > 0) parts.push(`${code} #${map[code]}`);
    }
    return parts.length ? parts.join(' / ') : '—';
  }

  function draftPosRankSortValue(profile) {
    const map = profile?.boardPosRanks;
    if (!map || typeof map !== 'object') return null;
    for (const code of posCodeList(profile)) {
      if (Number.isInteger(map[code]) && map[code] > 0) return map[code];
    }
    return null;
  }

  function referenceRoundLabel(boardK, snake = {}) {
    if (compareMod && typeof compareMod.referenceRoundLabel === 'function') {
      return compareMod.referenceRoundLabel(boardK, snake);
    }
    const k = Number(boardK);
    const teams = Number(snake.teams);
    const rounds = Number(snake.rounds);
    if (!Number.isInteger(k) || k < 1 || teams < 1 || rounds < 1) return '—';
    return k <= teams * rounds ? `第 ${Math.ceil(k / teams)} 轮` : '轮外';
  }

  function roundSortValue(boardK, snake = {}) {
    const k = Number(boardK);
    const teams = Number(snake.teams);
    if (!Number.isInteger(k) || k < 1 || !Number.isInteger(teams) || teams < 1) return null;
    return Math.ceil(k / teams);
  }

  const WEEKLY_FIELD_SPECS = {
    wGames: { stat: 'n', kind: 'count' },
    wAvg: { stat: 'mu', kind: 'score' },
    wMedian: { stat: 'median', kind: 'score', need: 2 },
    wStd: { stat: 'sd', kind: 'score', need: 2 },
    wP25: { stat: 'p25', kind: 'score', need: 2 },
    wHitRate: { stat: 'hitRate', kind: 'pct', need: 2, needsPositiveMean: true },
    wLowRate: { stat: 'lowRate', kind: 'pct', need: 2, needsPositiveMean: true },
    wStreak: { stat: 'streak', kind: 'count', need: 2, needsPositiveMean: true },
    wMax: { stat: 'max', kind: 'score' },
    wP75: { stat: 'p75', kind: 'score', need: 2 },
    wP90: { stat: 'p90', kind: 'score', need: 2 },
    wBoomRate: { stat: 'boomRate', kind: 'pct', need: 2, needsPositiveMean: true },
    wTop5: { stat: 'top5Count', kind: 'count', needRank: 5, eligibleKey: 'top5Eligible' },
    wTop10: { stat: 'top10Count', kind: 'count', needRank: 10, eligibleKey: 'top10Eligible' },
    wBest3: { stat: 'best3', kind: 'score', need: 3 },
    wLast: { stat: 'latest', kind: 'score' },
    wLast3: { stat: 'last3', kind: 'score', need: 3 },
    wLast5: { stat: 'last5', kind: 'score', need: 5 },
    wDelta5: { stat: 'diff5', kind: 'pctSigned', need: 5, needsPositiveMean: true },
  };

  function weeklyUnavailableHint(ctx) {
    if (ctx.doc && ctx.doc.ok === false) {
      return `周分未计算：${ctx.reason || ctx.doc.reason || '无可靠计分规则'}；显示 —，不套用默认规则`;
    }
    if (ctx.status === 'loading') return '周分数据按需加载中（Atlas 逐周分片），完成后显示';
    if (ctx.status === 'error') {
      return `周分数据加载失败：${ctx.reason || '未知错误'}；显示 —，不估算、不反推`;
    }
    if (ctx.status === 'unavailable') {
      return ctx.reason || '当前联盟计分规则不可用，周分未计算（不套用默认规则），显示 —';
    }
    if (ctx.status === 'ready' && ctx.doc) {
      return '该球员在当前周分文档中无记录（可能为基础名单/团队防守 D/ST，Atlas 无逐周数据），显示 —';
    }
    return '周分数据尚未加载（仅在进入周视图或含周字段的自定义视图时按需加载），显示 —';
  }

  function weeklyFieldHint(spec, stats) {
    if (!(stats?.n > 0)) {
      return '无有效已结算出场（N=0）：保留球员行并提示缺失，不把缺记录当作 0 分';
    }
    if (spec.needRank) {
      const eligible = Number(stats?.[spec.eligibleKey]) || 0;
      return `可评周不足（要求同周同位置完整有效样本 ≥${spec.needRank} 人，当前可评 ${eligible} 周，周分/位置样本不足时显示 —）`;
    }
    if (spec.need && (stats?.n || 0) < spec.need) {
      return `有效场次不足 ${spec.need} 场（n=${stats?.n || 0}），该指标不计算，显示 —`;
    }
    if (spec.needsPositiveMean && !(stats?.mu > 0)) {
      return `周均 μ 非正（μ=${weeklyMod ? weeklyMod.fmtScore(stats?.mu) : '—'}），阈值相关指标不适用，显示 —`;
    }
    return '';
  }

  function formatWeeklyValue(kind, raw) {
    if (!weeklyMod) return '—';
    if (kind === 'score') return weeklyMod.fmtScore(raw);
    if (kind === 'pct') return weeklyMod.fmtPct(raw);
    if (kind === 'pctSigned') return weeklyMod.fmtSignedPct(raw);
    return Number.isFinite(raw) ? String(raw) : '—';
  }

  function computeWeeklyField(field, profile, options) {
    const rawWeekly =
      options.weekly && typeof options.weekly === 'object'
        ? options.weekly
        : profile && profile.weeklyOption && typeof profile.weeklyOption === 'object'
          ? profile.weeklyOption
          : null;
    const ctx = {
      status: rawWeekly?.status || 'idle',
      doc: rawWeekly?.doc || null,
      record: rawWeekly?.record || null,
      reason: String(rawWeekly?.reason || rawWeekly?.error || ''),
    };
    if (!ctx.record && ctx.doc && weeklyMod && typeof weeklyMod.findRecord === 'function') {
      ctx.record = weeklyMod.findRecord(ctx.doc, profile);
    }
    if (!ctx.reason && ctx.doc && ctx.doc.ok === false && ctx.doc.reason) {
      ctx.reason = ctx.doc.reason;
    }
    if (field.decision) return decisionValue(field.id, ctx, profile, options);
    if (ctx.record?.pos === 'DST' && field.id === 'wGames')
      return { text: '13', value: 13, blocked: false, hint: 'W1–W14' };
    if (field.analysis) return analysisValue(field.id, ctx.doc?.ok === false ? null : ctx.record);
    if (field.spark) {
      let html = '';
      if (ctx.record && ctx.doc && ctx.doc.ok !== false && weeklyMod) {
        html = weeklyMod.renderSparkCellHtml(ctx.record, {
          name: profile?.name || ctx.record.name,
        });
      }
      return {
        text: html ? '' : '—',
        value: null,
        blocked: false,
        hint: html ? '' : weeklyUnavailableHint(ctx),
        html,
        spark: true,
        record: ctx.record || null,
      };
    }
    const spec = WEEKLY_FIELD_SPECS[field.id];
    if (!spec || !weeklyMod) {
      return { text: '—', value: null, blocked: false, hint: '周分算法模块未加载，显示 —' };
    }
    if (!ctx.record || (ctx.doc && ctx.doc.ok === false)) {
      return { text: '—', value: null, blocked: false, hint: weeklyUnavailableHint(ctx) };
    }
    const stats = ctx.record.stats || {};
    const raw = stats[spec.stat];
    const value =
      raw !== null && raw !== undefined && Number.isFinite(Number(raw)) ? Number(raw) : null;
    if (value === null) {
      return {
        text: '—',
        value: null,
        blocked: false,
        hint: weeklyFieldHint(spec, stats),
        record: ctx.record,
      };
    }
    return {
      text: formatWeeklyValue(spec.kind, value),
      value,
      blocked: false,
      hint: '',
      record: ctx.record,
    };
  }

  /**
   * 统一字段取值：返回 { text, value, blocked, hint }。
   * value 用于原值排序（如 avg 用未四舍五入的 total/games），text 用于展示（得分保留两位）。
   * WB-08 周分字段依赖 options.weekly = { status, doc, record, reason }；缺数据显 — 并给出原因。
   */
  function computeField(fieldId, profile = {}, options = {}) {
    const field = FIELD_MAP[fieldId];
    if (!field) return { text: '—', value: null, blocked: true, hint: '未知字段' };
    const boardAllowed = Boolean(options.boardAllowed);
    const snake = options.snake || {};
    if (isFieldBlocked(fieldId, boardAllowed)) {
      return {
        text: '—',
        value: null,
        blocked: true,
        hint: '依赖历史参考榜：G2/G3 未开放或参考榜未加载/未授权，已按门禁显示 — 并禁用排序',
      };
    }
    if (field.weekly) return computeWeeklyField(field, profile, options);
    switch (fieldId) {
      case 'team': {
        const team = String(profile.team || '')
          .trim()
          .toUpperCase();
        return { text: team || '—', value: team || null, blocked: false, hint: '' };
      }
      case 'pr': {
        const text = draftPosRankText(profile);
        return { text, value: draftPosRankSortValue(profile), blocked: false, hint: '' };
      }
      case 'round': {
        const text = referenceRoundLabel(profile.boardK, snake);
        return {
          text,
          value: roundSortValue(profile.boardK, snake),
          blocked: false,
          hint: '',
        };
      }
      case 'bye': {
        const w = Number(profile.bye);
        const ok = Number.isInteger(w) && w >= 1 && w <= 30;
        return { text: ok ? `W${w}` : '—', value: ok ? w : null, blocked: false, hint: '' };
      }
      case 'pts': {
        const total = Number(profile.total);
        const ok = profile.total !== null && profile.total !== undefined && Number.isFinite(total);
        return {
          text: ok ? total.toFixed(2) : '—',
          value: ok ? total : null,
          blocked: false,
          hint: '',
        };
      }
      case 'avg': {
        const v = avgOf(profile.total, profile.games);
        return {
          text: v === null ? '—' : v.toFixed(2),
          value: v,
          blocked: false,
          hint: v === null ? '出场数为 0 或缺少出场/总分数据，场均显示 —' : '',
        };
      }
      case 'games': {
        const g = Number(profile.games);
        const ok =
          profile.games !== null && profile.games !== undefined && Number.isFinite(g) && g >= 0;
        return { text: ok ? String(g) : '—', value: ok ? g : null, blocked: false, hint: '' };
      }
      case 'draftDelta': {
        const k = profile.boardK,
          adp = profile.adpW13;
        const ok = Number.isInteger(k) && k > 0 && Number.isFinite(adp) && adp > 0;
        const v = ok ? Number((k - adp).toFixed(2)) : null;
        return {
          value: v,
          text: v === null ? '—' : '≈ ' + (v > 0 ? '+' : '') + v.toFixed(2),
          blocked: !ok,
          hint: '选秀排名 − W13 ADP' + (ok ? '' : '，缺少可用排名或 ADP'),
        };
      }
      case 'sr': {
        const r = Number(profile.seasonPosRank);
        const ok = Number.isInteger(r) && r >= 1;
        return {
          text: ok ? [profile.pos, r].filter(Boolean).join(' ') : '—',
          value: ok ? r : null,
          blocked: false,
          hint: '',
        };
      }
      default:
        return { text: '—', value: null, blocked: true, hint: '未实现字段' };
    }
  }

  function newCustomId(items) {
    const existing = new Set((items || []).map((i) => i.id));
    const rand = Math.random().toString(36).slice(2, 8);
    const base = `cv_${Date.now().toString(36)}_${rand}`;
    let id = base;
    let n = 1;
    while (existing.has(id)) id = `${base}_${n++}`;
    return id;
  }

  /** 版本化存储：只保存 { version, defaultId, items:[{id,name,cols}] }，绝不保存球员数据。 */
  function createViewStore(storage) {
    const state = { version: STORAGE_VERSION, defaultId: DEFAULT_VIEW_ID, items: [] };
    let currentId = DEFAULT_VIEW_ID;
    let persisted = true;
    let lastNotice = '';
    const warnings = [];

    function rememberWarning(text) {
      if (text && !warnings.includes(text)) warnings.push(text);
      if (text) lastNotice = text;
    }

    function setStorageNotice(text) {
      lastNotice = text;
    }

    function persist() {
      if (!storage || typeof storage.setItem !== 'function') {
        persisted = false;
        setStorageNotice('浏览器本地存储不可用：自定义视图仅在本次会话内有效，刷新后不会保留。');
        return false;
      }
      try {
        storage.setItem(
          STORAGE_KEY,
          JSON.stringify({
            version: STORAGE_VERSION,
            defaultId: state.defaultId,
            items: state.items.map((v) => ({ id: v.id, name: v.name, cols: v.cols.slice() })),
          })
        );
        persisted = true;
        return true;
      } catch (_err) {
        persisted = false;
        setStorageNotice(
          '本地存储已满或被禁用：本次修改已保留在内存中可继续会话内使用，但刷新后不会保留。'
        );
        return false;
      }
    }

    function load() {
      if (!storage || typeof storage.getItem !== 'function') {
        persisted = false;
        setStorageNotice('浏览器本地存储不可用：将以内存模式继续，会话内可正常使用自定义视图。');
        return;
      }
      let raw = null;
      try {
        raw = storage.getItem(STORAGE_KEY);
      } catch (_err) {
        persisted = false;
        setStorageNotice('读取本地存储被拒绝：已切换为内存模式，会话内可正常使用。');
        return;
      }
      if (!raw) return;
      let parsed = null;
      try {
        parsed = JSON.parse(raw);
      } catch (_err) {
        rememberWarning(
          '检测到损坏的视图缓存（非合法 JSON），已忽略并回退到综合信息；下次保存时将覆盖坏缓存。'
        );
        return;
      }
      if (
        !isPlainObject(parsed) ||
        Number(parsed.version) !== STORAGE_VERSION ||
        !Array.isArray(parsed.items)
      ) {
        rememberWarning('视图缓存版本或结构不受支持，已忽略并回退到综合信息。');
        return;
      }
      const items = [];
      for (const entry of parsed.items) {
        if (!isPlainObject(entry) || typeof entry.id !== 'string' || !entry.id.trim()) {
          rememberWarning('已跳过 1 条结构损坏的自定义视图记录。');
          continue;
        }
        const id = entry.id.trim();
        if (findBuiltinView(id) || items.some((v) => v.id === id)) {
          rememberWarning(`已跳过保留或重复视图 ID：${id}`);
          continue;
        }
        const nameCheck = validateName(entry.name, items, id);
        if (!nameCheck.ok) {
          rememberWarning(`已跳过名称无效的自定义视图（${nameCheck.error}）`);
          continue;
        }
        const { cols, skipped } = cleanCols(entry.cols);
        if (skipped.length) {
          rememberWarning(
            `视图「${nameCheck.name}」包含已下线或未知字段，已自动跳过：${skipped.join('、')}。`
          );
        }
        if (!cols.length) {
          rememberWarning(`视图「${nameCheck.name}」已无有效动态字段，已跳过该视图。`);
          continue;
        }
        items.push({ id, name: nameCheck.name, cols });
      }
      let defaultId = String(parsed.defaultId || DEFAULT_VIEW_ID);
      if (!getViewById(items, defaultId)) {
        rememberWarning('原默认视图已不存在或已损坏，已自动回退为综合信息。');
        defaultId = DEFAULT_VIEW_ID;
      }
      state.items = items;
      state.defaultId = defaultId;
      currentId = defaultId;
    }

    load();

    return {
      STORAGE_KEY,
      getState() {
        return {
          version: STORAGE_VERSION,
          defaultId: state.defaultId,
          items: state.items.map((v) => ({ id: v.id, name: v.name, cols: v.cols.slice() })),
        };
      },
      listViews() {
        const builtins = BUILTIN_VIEWS.map((v) => ({
          id: v.id,
          name: v.name,
          cols: v.cols.slice(),
          builtin: true,
        }));
        const customs = state.items.map((v) => ({ ...v, cols: v.cols.slice(), builtin: false }));
        return [...builtins, ...customs];
      },
      getCurrentId() {
        return currentId;
      },
      getDefaultId() {
        return state.defaultId;
      },
      getCurrentView() {
        return getViewById(state.items, currentId) || getViewById(state.items, DEFAULT_VIEW_ID);
      },
      getDefaultView() {
        return (
          getViewById(state.items, state.defaultId) || getViewById(state.items, DEFAULT_VIEW_ID)
        );
      },
      getWarnings() {
        return warnings.slice();
      },
      getNotice() {
        return lastNotice;
      },
      clearNotice() {
        lastNotice = '';
      },
      isPersisted() {
        return persisted;
      },
      selectView(id) {
        const view = getViewById(state.items, String(id || ''));
        if (!view) return null;
        currentId = view.id;
        lastNotice = '';
        return view;
      },
      buildDraft(viewId, opts = {}) {
        const source = viewId ? getViewById(state.items, viewId) : null;
        if (source) {
          return {
            editId: source.builtin ? null : source.id,
            sourceId: source.id,
            saveAs: Boolean(source.builtin),
            name: source.builtin ? '' : source.name,
            cols: source.cols.slice(),
            isDefault: state.defaultId === source.id,
          };
        }
        const fallback = Array.isArray(opts.cols) ? cleanCols(opts.cols).cols : [];
        const cols = fallback.length
          ? fallback
          : getViewById(state.items, currentId)?.cols.slice() || ['team'];
        return {
          editId: null,
          sourceId: null,
          saveAs: false,
          name: String(opts.name || ''),
          cols,
          isDefault: false,
        };
      },
      validateDraft(draft) {
        return validateDraft(draft, state);
      },
      saveDraft(draft, mode) {
        const saveAs =
          mode === 'saveAs' ||
          Boolean(draft && draft.saveAs) ||
          !draft ||
          !draft.editId ||
          !state.items.some((v) => v.id === draft.editId);
        const check = validateDraft({ ...(draft || {}), saveAs }, state);
        if (!check.ok) return { ok: false, error: check.error };
        let id;
        if (!saveAs) {
          const target = state.items.find((v) => v.id === draft.editId);
          target.name = check.name;
          target.cols = check.cols.slice();
          id = target.id;
          if (draft.isDefault) state.defaultId = id;
          else if (state.defaultId === id) state.defaultId = DEFAULT_VIEW_ID;
        } else {
          id = newCustomId(state.items);
          state.items.push({ id, name: check.name, cols: check.cols.slice() });
          if (draft.isDefault) state.defaultId = id;
        }
        currentId = id;
        const persistedOk = persist();
        return {
          ok: true,
          id,
          persisted: persistedOk,
          warning: persistedOk ? '' : lastNotice,
          skipped: check.skipped,
        };
      },
      renameView(id, name) {
        const target = state.items.find((v) => v.id === id);
        if (!target) {
          return {
            ok: false,
            error: findBuiltinView(id)
              ? '内置视图不可改名，可通过编辑器另存后改名。'
              : '要改名的自定义视图不存在。',
          };
        }
        const check = validateName(name, state.items, id);
        if (!check.ok) return { ok: false, error: check.error };
        target.name = check.name;
        const persistedOk = persist();
        return { ok: true, persisted: persistedOk, warning: persistedOk ? '' : lastNotice };
      },
      setDefault(id) {
        const view = getViewById(state.items, id);
        if (!view) return { ok: false, error: '该视图不存在，无法设为默认视图。' };
        state.defaultId = view.id;
        const persistedOk = persist();
        return { ok: true, persisted: persistedOk, warning: persistedOk ? '' : lastNotice };
      },
      deleteView(id) {
        if (findBuiltinView(id)) {
          return { ok: false, error: '内置视图不可删除。' };
        }
        const idx = state.items.findIndex((v) => v.id === id);
        if (idx < 0) return { ok: false, error: '该自定义视图不存在或已被删除。' };
        state.items.splice(idx, 1);
        if (state.defaultId === id || currentId === id) {
          if (state.defaultId === id) state.defaultId = DEFAULT_VIEW_ID;
          currentId = DEFAULT_VIEW_ID;
        }
        const persistedOk = persist();
        return { ok: true, persisted: persistedOk, warning: persistedOk ? '' : lastNotice };
      },
      restoreGeneral() {
        state.defaultId = DEFAULT_VIEW_ID;
        currentId = DEFAULT_VIEW_ID;
        const persistedOk = persist();
        return { ok: true, persisted: persistedOk, warning: persistedOk ? '' : lastNotice };
      },
      getStorageKey() {
        return STORAGE_KEY;
      },
      setNotice(text) {
        setStorageNotice(String(text || ''));
      },
    };
  }

  function renderTriggerInner(currentView, open) {
    const eyeSvg =
      '<svg class="center-view-eye" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/></svg>';
    return (
      eyeSvg +
      `<span class="center-view-trigger-label" data-view-current-name="1">${esc(currentView?.name || '综合信息')}</span>` +
      `<span class="center-view-caret" aria-hidden="true">${open ? '▴' : '▾'}</span>`
    );
  }

  /** 下拉菜单：内置 5 项（综合信息 / 赛季得分 / 得分稳定性 / 爆发力 / 得分趋势）+ 自定义项；标注当前勾号与默认徽标。 */
  function renderViewMenuHtml(opts = {}) {
    const views = Array.isArray(opts.views) ? opts.views : BUILTIN_VIEWS;
    const currentId = opts.currentId || DEFAULT_VIEW_ID;
    const defaultId = opts.defaultId || DEFAULT_VIEW_ID;
    const currentView = views.find((v) => v.id === currentId) ||
      views[0] || { id: DEFAULT_VIEW_ID, name: '综合信息' };
    const open = Boolean(opts.open);
    const trigger =
      `<button type="button" id="center-view-trigger" class="center-view-trigger${open ? ' is-open' : ''}" ` +
      `data-center-action="view-menu-toggle" aria-haspopup="menu" aria-expanded="${open ? 'true' : 'false'}" aria-controls="center-view-dropdown" aria-label="切换信息视图">` +
      renderTriggerInner(currentView, open) +
      '</button>';

    const itemHtml = (v) => {
      const isCurrent = v.id === currentId;
      const isDefault = v.id === defaultId;
      return (
        `<button type="button" role="menuitemradio" aria-checked="${isCurrent ? 'true' : 'false'}" ` +
        `class="center-view-option${isCurrent ? ' is-current' : ''}" data-center-action="view-select" data-view-id="${esc(v.id)}">` +
        `<span class="center-view-check" aria-hidden="true">${isCurrent ? '✓' : ''}</span>` +
        `<span class="center-view-option-name">${esc(v.name)}</span>` +
        (isDefault ? '<span class="center-view-default-badge">默认</span>' : '') +
        (!v.builtin ? '<span class="center-view-kind-badge">自定义</span>' : '') +
        '</button>'
      );
    };

    const currentIsCustom = !isBuiltinViewId(currentView.id);
    const menu =
      `<div id="center-view-dropdown" class="center-view-dropdown" role="menu" aria-label="信息视图列表"${open ? '' : ' hidden'}>` +
      `<div class="center-view-group-label">选择信息视图</div>` +
      views.map(itemHtml).join('') +
      '<div class="center-view-sep" role="separator"></div>' +
      '<div class="center-view-menu-actions">' +
      '<button type="button" role="menuitem" class="center-view-action" data-center-action="view-new" data-view-action="new">＋ 新建自定义视图</button>' +
      '<button type="button" role="menuitem" class="center-view-action" data-center-action="view-edit" data-view-action="edit">编辑当前视图</button>' +
      (currentId !== defaultId
        ? '<button type="button" role="menuitem" class="center-view-action" data-center-action="view-set-default-current" data-view-action="set-default">将当前视图设为默认</button>'
        : '') +
      '<button type="button" role="menuitem" class="center-view-action" data-center-action="view-restore-general" data-view-action="restore-general">恢复综合信息</button>' +
      (currentIsCustom
        ? '<button type="button" role="menuitem" class="center-view-action is-danger" data-center-action="view-delete-current" data-view-action="delete">删除当前自定义视图</button>'
        : '') +
      '</div>' +
      (opts.contextText
        ? `<div class="center-view-context" data-view-context="1">${esc(opts.contextText)}</div>`
        : '') +
      (opts.notice
        ? `<div class="center-view-notice" data-view-notice="1">${esc(opts.notice)}</div>`
        : '') +
      '</div>';

    return `<div class="center-view-menu-inner">${trigger}${menu}</div>`;
  }

  function typeTagHtml(field) {
    return `<span class="center-view-type-tag type-${esc(field.type)}">${esc(field.typeLabel)}</span>`;
  }

  /** 自定义编辑器：左侧可选字段、右侧当前列顺序（按钮 + 拖拽双通道）。 */
  function renderEditorHtml(opts = {}) {
    const draft = opts.draft || { editId: null, name: '', cols: ['team'], isDefault: false };
    const boardAllowed = Boolean(opts.boardAllowed);
    const error = String(opts.error || '');
    const fixedLockHint = opts.lockHint ? String(opts.lockHint) : FIXED_LOCKED_REASON;
    const title = draft.editId
      ? '编辑自定义视图'
      : draft.sourceId
        ? '基于现有视图新建'
        : '新建自定义视图';
    const chipHtml = (f) => {
      const selected = draft.cols.includes(f.id);
      const gateTag =
        f.requiresBoard && !boardAllowed
          ? '<span class="center-view-gate-tag">无榜显 —</span>'
          : '';
      const weeklyTag = f.weekly ? '<span class="center-view-weekly-tag">周分按需</span>' : '';
      const dirNote = f.spark
        ? '图形列，不参与排序'
        : `默认排序：${f.defaultDir === 'desc' ? '降序' : '升序'}`;
      return (
        `<button type="button" class="center-view-field-chip${selected ? ' is-selected' : ''}" ` +
        `data-center-action="view-toggle-field" data-field-id="${esc(f.id)}" aria-pressed="${selected ? 'true' : 'false'}" ` +
        `title="${esc(f.label)}（单位：${esc(f.unit)}；${esc(dirNote)}）">` +
        `<span class="center-view-chip-label">${esc(f.label)}</span>` +
        `<span class="center-view-chip-tags">${typeTagHtml(f)}${gateTag}${weeklyTag}</span>` +
        `<span class="center-view-chip-state" aria-hidden="true">${selected ? '✓' : '＋'}</span>` +
        '</button>'
      );
    };
    const availableHtml = FIELD_GROUPS.map((group) => {
      const fields = FIELDS.filter((f) => (f.group || 'basic') === group.id);
      if (!fields.length) return '';
      return (
        `<div class="center-view-field-group" data-field-group="${esc(group.id)}">` +
        `<h4 class="center-view-field-group-title">${esc(group.label)} <span>${fields.length}</span></h4>` +
        `<div class="center-view-field-group-chips">${fields.map(chipHtml).join('')}</div>` +
        '</div>'
      );
    }).join('');

    const orderHtml = draft.cols
      .map((id, idx) => {
        const f = FIELD_MAP[id];
        if (!f) return '';
        return (
          `<li class="center-view-order-item" draggable="true" data-view-order-item="1" data-field-id="${esc(f.id)}">` +
          `<span class="center-view-drag-handle" aria-hidden="true" title="可拖拽排序">⠿</span>` +
          `<span class="center-view-order-index" aria-hidden="true">${idx + 1}</span>` +
          `<span class="center-view-order-label">${esc(f.label)}${typeTagHtml(f)}</span>` +
          `<span class="center-view-order-btns">` +
          `<button type="button" class="center-view-mini-btn" data-center-action="view-move-up" data-field-id="${esc(f.id)}" aria-label="上移 ${esc(f.label)}" title="上移"${idx === 0 ? ' disabled' : ''}>↑</button>` +
          `<button type="button" class="center-view-mini-btn" data-center-action="view-move-down" data-field-id="${esc(f.id)}" aria-label="下移 ${esc(f.label)}" title="下移"${idx === draft.cols.length - 1 ? ' disabled' : ''}>↓</button>` +
          `<button type="button" class="center-view-mini-btn is-remove" data-center-action="view-remove-field" data-field-id="${esc(f.id)}" aria-label="移除 ${esc(f.label)}" title="移除该字段">×</button>` +
          '</span></li>'
        );
      })
      .join('');

    const fixedHtml = FIXED_COLS.map(
      (c) =>
        `<button type="button" class="center-view-fixed-chip" data-center-action="view-locked-col" data-fixed-id="${esc(c.id)}" aria-label="固定列 ${esc(c.label)}（点击查看不可删除原因）">` +
        `<span aria-hidden="true">🔒</span> ${esc(c.label)}</button>`
    ).join('');

    return (
      '<div class="center-view-editor-backdrop" data-center-action="view-backdrop" aria-hidden="true"></div>' +
      `<div class="center-view-editor-dialog" role="dialog" aria-modal="true" aria-labelledby="center-view-editor-title">` +
      `<div class="center-view-editor-head"><h2 id="center-view-editor-title">${title}</h2>` +
      `<p class="center-view-editor-sub">仅保存字段 ID 与顺序（2026 赛季），不保存任何球员数据。可取消编辑而不写入草稿。</p>` +
      `<button type="button" class="center-view-editor-close" data-center-action="view-cancel" aria-label="取消并关闭编辑器">×</button></div>` +
      `<div class="center-view-editor-body">` +
      `<section class="center-view-editor-col" aria-label="可选字段"><h3>可选字段（${FIELDS.length}）</h3>` +
      '<p class="center-view-editor-hint">点击字段即可加入或移出右侧列顺序；周分字段仅在含周字段的视图首次进入时按需加载。</p>' +
      `<div class="center-view-available-list">${availableHtml}</div>` +
      '<div class="center-view-fixed-box"><h4>固定身份列（不可删除）</h4>' +
      `<div class="center-view-fixed-list">${fixedHtml}</div>` +
      `<p class="center-view-fixed-hint">${esc(fixedLockHint)}</p></div>` +
      '</section>' +
      `<section class="center-view-editor-col" aria-label="当前列顺序"><h3>当前列顺序（<span data-view-col-count="1">${draft.cols.length}</span> 个动态字段）</h3>` +
      '<p class="center-view-editor-hint">使用 ↑ / ↓ 按钮或鼠标拖拽调整显示顺序。</p>' +
      `<ol class="center-view-order-list" data-view-order-list="1">${orderHtml}</ol>` +
      `<div class="center-view-draft-settings">` +
      `<label class="center-view-name-field"><span>视图名称</span><input type="text" id="center-view-name" class="atlas-input" data-view-name-input="1" maxlength="${MAX_NAME_LEN}" value="${esc(draft.name)}" placeholder="例如：跑卫观察（必填、不可重名）" autocomplete="off" /></label>` +
      `<label class="center-view-default-field"><input type="checkbox" data-view-default-input="1"${draft.isDefault ? ' checked' : ''} /> <span>设为默认视图（刷新后自动恢复此视图）</span></label>` +
      `</div>` +
      `<p class="center-view-editor-error" role="alert" data-view-editor-error="1"${error ? '' : ' hidden'}>${esc(error)}</p>` +
      '</section></div>' +
      `<div class="center-view-editor-foot">` +
      `<button type="button" class="button ghost center-view-danger-btn" data-center-action="view-delete-editor" data-view-action="delete"${draft.editId ? '' : ' disabled title="仅已保存的自定义视图可删除；内置视图不可删除"'}>删除</button>` +
      `<span class="center-view-foot-spacer"></span>` +
      '<button type="button" class="button ghost" data-center-action="view-cancel">取消</button>' +
      '<button type="button" class="button ghost" data-center-action="view-save-as">另存为新视图</button>' +
      `<button type="button" class="button primary" data-center-action="view-save">${draft.editId ? '保存并应用' : '保存为新视图'}</button>` +
      '</div></div>'
    );
  }

  /** 动态字段单元格（固定身份列之外）；带 data-label 便于窄屏标签网格。 */
  /** 按指定动态字段原值排序（avg 使用未舍入的 total/games）；缺值恒排末尾，并列按稳定键升序。 */
  function sortRowsByViewField(rows, fieldId, sort = {}, resolveProfile, options = {}) {
    const dir = sort.dir === 'desc' ? -1 : 1;
    const list = Array.isArray(rows) ? rows : [];
    const values = new Map();
    for (const row of list) {
      const profile = typeof resolveProfile === 'function' ? resolveProfile(row) : row;
      values.set(row, computeField(fieldId, profile, options).value);
    }
    return list.slice().sort((a, b) => {
      const va = values.get(a);
      const vb = values.get(b);
      const missingA = va === null || va === undefined || va === '';
      const missingB = vb === null || vb === undefined || vb === '';
      const ka = String(a?.id || a?.playerKey || a?.espnId || '');
      const kb = String(b?.id || b?.playerKey || b?.espnId || '');
      const tie = ka < kb ? -1 : ka > kb ? 1 : 0;
      if (missingA && missingB) return tie;
      if (missingA) return 1;
      if (missingB) return -1;
      let cmp;
      if (typeof va === 'number' && typeof vb === 'number') cmp = va === vb ? 0 : va < vb ? -1 : 1;
      else {
        const sa = String(va);
        const sb = String(vb);
        cmp = sa < sb ? -1 : sa > sb ? 1 : 0;
      }
      return cmp !== 0 ? cmp * dir : tie;
    });
  }

  function renderFieldCellHtml(fieldId, info) {
    const field = FIELD_MAP[fieldId];
    if (!field) return '<td class="c-field" data-label="未知">—</td>';
    const titleAttr = info.hint ? ` title="${esc(info.hint)}"` : '';
    const cls = `c-field c-field-${field.id}${info.blocked ? ' is-gated' : ''}${field.spark ? ' is-graphic' : ''}`;
    const valAttr =
      info.value === null || info.value === undefined
        ? ''
        : ` data-value="${esc(String(info.value))}"`;
    let body = field.spark && info.html ? info.html : esc(info.text);
    if (
      ['wHitRate', 'wLowRate', 'wBoomRate', 'attend'].includes(fieldId) &&
      Number.isFinite(info.value)
    ) {
      const pct = Math.min(100, Math.max(0, info.value * 100)).toFixed(1);
      body = '<span class="rate-meter" style="--rate:' + pct + '%">' + body + '</span>';
    }
    return (
      `<td class="${cls}" data-field-id="${esc(field.id)}" data-label="${esc(field.label)}"${valAttr}${titleAttr}>` +
      body +
      '</td>'
    );
  }

  const api = {
    analysisLayout,
    analysisCaption,
    STORAGE_KEY,
    STORAGE_VERSION,
    SEASON,
    MAX_NAME_LEN,
    DEFAULT_VIEW_ID,
    SEASON_VIEW_ID,
    STABILITY_VIEW_ID,
    BOOM_VIEW_ID,
    TREND_VIEW_ID,
    FIXED_COLS,
    FIXED_COL_IDS,
    FIXED_LOCKED_REASON,
    FIELD_GROUPS,
    FIELDS,
    FIELD_MAP,
    FIELD_IDS,
    BUILTIN_VIEWS,
    BUILTIN_VIEW_IDS,
    STABILITY_COLS,
    BOOM_COLS,
    TREND_COLS,
    WEEKLY_FIELD_SPECS,
    isBuiltinViewId,
    isFieldSortable,
    cleanCols,
    getViewById,
    validateName,
    validateDraft,
    fixedColLockReason,
    isFieldBlocked,
    defaultDirForField,
    resolveSortAfterViewChange,
    computeSeasonPosRanks,
    avgOf,
    computeField,
    sortRowsByViewField,
    createViewStore,
    renderViewMenuHtml,
    renderEditorHtml,
    renderFieldCellHtml,
  };
  root.JFFLAtlasCenterViews = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
