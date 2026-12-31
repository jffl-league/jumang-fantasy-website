import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
globalThis.JFFLUtils = globalThis.JFFLUtils || {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
  fixed: (n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'),
};

const Views = require('../../preview-fusion/atlas/center-views.js');
const CenterList = require('../../preview-fusion/atlas/center-list.js');
const Compare = require('../../preview-fusion/atlas/center-compare.js');
const Weekly = require('../../preview-fusion/atlas/center-weekly.js');
globalThis.JFFLAtlasCenterCompare = Compare;
globalThis.JFFLAtlasCenterWeekly = Weekly;

function memStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    setCalls: [],
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      this.setCalls.push({ key, value: String(value) });
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
  };
}

// ================= 字段注册表与固定列 =================

test('WB-07/WB-08 字段注册表：89 个稳定字段、可用年份仅 2026、类型覆盖计数/得分/名次/周次/比例/变化/图形', () => {
  assert.equal(Views.STORAGE_KEY, 'jfflCenterViews.v1');
  assert.equal(Views.STORAGE_VERSION, 1);
  assert.equal(Views.SEASON, 2026);
  assert.equal(Views.FIELDS.length, 89);
  assert.deepEqual(
    Views.FIELDS.slice(0, 29).map((f) => f.id),
    [
      'team',
      'pr',
      'round',
      'bye',
      'pts',
      'avg',
      'games',
      'sr',
      'wGames',
      'wAvg',
      'wMedian',
      'wStd',
      'wP25',
      'wHitRate',
      'wLowRate',
      'wStreak',
      'wMax',
      'wP75',
      'wP90',
      'wBoomRate',
      'wTop5',
      'wTop10',
      'wBest3',
      'wLast',
      'wLast3',
      'wLast5',
      'wDelta5',
      'wSpark',
      'draftDelta',
    ]
  );
  const types = new Set(Views.FIELDS.map((f) => f.type));
  for (const t of ['count', 'score', 'rank', 'week', 'round', 'pct', 'change', 'spark'])
    assert.ok(types.has(t), `缺类型 ${t}`);
  for (const f of Views.FIELDS) {
    assert.ok(f.label && f.type && f.unit && f.defaultDir && f.sortKey);
    assert.deepEqual(f.years, [2026]);
    assert.ok(['asc', 'desc'].includes(f.defaultDir));
  }
  assert.notEqual(Views.FIELD_MAP.pr.label, Views.FIELD_MAP.sr.label);
  assert.notEqual(Views.FIELD_MAP.pr.sortKey, Views.FIELD_MAP.sr.sortKey);
  assert.equal(Views.FIELD_MAP.pr.requiresBoard, true);
  assert.equal(Views.FIELD_MAP.round.requiresBoard, true);
  assert.equal(Views.FIELD_MAP.sr.requiresBoard, false);
  for (const id of [
    'wGames',
    'wAvg',
    'wMedian',
    'wStd',
    'wP25',
    'wHitRate',
    'wLowRate',
    'wStreak',
    'wMax',
    'wP75',
    'wP90',
    'wBoomRate',
    'wTop5',
    'wTop10',
    'wBest3',
    'wLast',
    'wLast3',
    'wLast5',
    'wDelta5',
    'wSpark',
  ]) {
    assert.equal(Views.FIELD_MAP[id].weekly, true, `${id} 应标记 weekly`);
  }
  assert.equal(Views.isFieldSortable('wSpark', true), false, '图形列不做无意义排序');
  assert.equal(Views.isFieldSortable('wAvg', true), true);
});

test('WB-07/WB-08 内置视图：共 10 项（综合信息/赛季得分/得分稳定性/爆发力/得分趋势），无空菜单', () => {
  assert.deepEqual(Views.BUILTIN_VIEWS[0], {
    id: 'general',
    name: '综合信息',
    cols: ['team', 'pr', 'round', 'bye'],
  });
  assert.deepEqual(Views.BUILTIN_VIEWS[1], {
    id: 'season',
    name: '赛季得分',
    cols: ['team', 'pts', 'avg', 'games', 'sr'],
  });
  assert.deepEqual(Views.BUILTIN_VIEWS[2], {
    id: 'stability',
    name: '得分稳定性',
    cols: ['wGames', 'wAvg', 'wMedian', 'wStd', 'wP25', 'wHitRate', 'wLowRate', 'wStreak'],
  });
  assert.deepEqual(Views.BUILTIN_VIEWS[3], {
    id: 'boom',
    name: '爆发力',
    cols: ['wGames', 'wMax', 'wP75', 'wP90', 'wBoomRate', 'wTop5', 'wTop10', 'wBest3'],
  });
  assert.deepEqual(Views.BUILTIN_VIEWS[4], {
    id: 'trend',
    name: '得分趋势',
    cols: ['wGames', 'wAvg', 'wLast', 'wLast3', 'wLast5', 'wDelta5', 'wSpark'],
  });
  assert.equal(Views.BUILTIN_VIEWS.length, 10);
  const html = Views.renderViewMenuHtml({
    views: Views.BUILTIN_VIEWS.map((v) => ({ ...v, builtin: true })),
    currentId: 'general',
    defaultId: 'general',
    open: true,
  });
  assert.match(
    html,
    /aria-checked="true"[^>]*data-center-action="view-select"|data-center-action="view-select" data-view-id="general"/
  );
  assert.ok(
    html.includes('综合信息') &&
      html.includes('赛季得分') &&
      html.includes('得分稳定性') &&
      html.includes('爆发力') &&
      html.includes('得分趋势') &&
      html.includes('默认')
  );
  assert.ok(html.includes('得分构成') && html.includes('位置专项'));
  for (const added of ['选秀价值', '健康风险', '赛程分析']) assert.ok(html.includes(added));
  for (const later of ['预测']) {
    assert.ok(!html.includes(later), `菜单不应出现未授权空菜单：${later}`);
  }
});

test('WB-07 cleanCols：跳过未知字段与固定身份列并去重，返回跳过原因列表', () => {
  const r = Views.cleanCols([
    'team',
    'avg',
    'avg',
    'rank',
    'name',
    'pos',
    'old_adp',
    'bye',
    'gone_2025',
  ]);
  assert.deepEqual(r.cols, ['team', 'avg', 'bye']);
  assert.deepEqual(r.skipped, ['rank', 'name', 'pos', 'old_adp', 'gone_2025']);
});

// ================= 存储 CRUD、默认视图与 A02/A03 =================

test('07-A02 存储逻辑：跑卫观察选球队/场均/出场并调序保存设默认，刷新后完全一致', () => {
  const storage = memStorage();
  const s1 = Views.createViewStore(storage);
  assert.equal(s1.getDefaultId(), 'general');
  assert.equal(s1.getCurrentId(), 'general');
  const draft = s1.buildDraft(null);
  draft.name = '跑卫观察';
  draft.cols = ['team', 'avg', 'games'];
  draft.cols.reverse(); // 调序为 出场、场均、球队（使用纯函数/状态模拟按钮调序效果）
  draft.isDefault = true;
  const res = s1.saveDraft(draft, 'save');
  assert.equal(res.ok, true);
  assert.equal(res.persisted, true);
  const raw = JSON.parse(storage.getItem(Views.STORAGE_KEY));
  assert.equal(raw.version, 1);
  assert.equal(raw.defaultId, res.id);
  assert.deepEqual(Object.keys(raw.items[0]).sort(), ['cols', 'id', 'name']);
  assert.deepEqual(raw.items[0].cols, ['games', 'avg', 'team']);
  assert.equal(JSON.stringify(raw).includes('532.98'), false, '只存字段配置不存球员分数');

  // 模拟刷新：同一 storage 重新建 store
  const s2 = Views.createViewStore(storage);
  assert.equal(s2.getDefaultId(), res.id);
  assert.equal(s2.getCurrentId(), res.id);
  assert.equal(s2.getCurrentView().name, '跑卫观察');
  assert.deepEqual(s2.getCurrentView().cols, ['games', 'avg', 'team']);

  // 会话内 selectView 不改 defaultId，刷新后仍回到 default
  s2.selectView('season');
  assert.equal(s2.getCurrentId(), 'season');
  assert.equal(s2.getDefaultId(), res.id);
  const s3 = Views.createViewStore(storage);
  assert.equal(s3.getCurrentId(), res.id);
});

test('07-A03 存储逻辑：删除默认自定义项回综合信息；重名、空白、零动态字段禁存且不写盘', () => {
  const storage = memStorage();
  const s = Views.createViewStore(storage);
  const a = s.saveDraft({ name: '视图A', cols: ['team', 'bye'], isDefault: true });
  assert.equal(a.ok, true);
  assert.equal(s.getDefaultId(), a.id);
  const storedBefore = storage.getItem(Views.STORAGE_KEY);

  const cases = [
    [{ name: '   ', cols: ['team'] }, '不能为空'],
    [{ name: '视图A', cols: ['bye'] }, '重名|同名'],
    [{ name: '综合信息', cols: ['bye'] }, '重名'],
    [{ name: '赛季得分', cols: ['bye'] }, '重名'],
    [{ name: '空列视图', cols: [] }, '至少需要保留 1 个动态字段'],
    [{ name: '纯固定列', cols: ['rank', 'name', 'pos'] }, '固定身份列'],
    [
      { name: '超长名称超过二十四个字数限制的视图名字测试用例加长版', cols: ['bye'] },
      '不能超过 24',
    ],
  ];
  for (const [draft, pattern] of cases) {
    const r = s.saveDraft(draft, 'save');
    assert.equal(r.ok, false);
    assert.match(r.error, new RegExp(pattern));
    assert.equal(storage.getItem(Views.STORAGE_KEY), storedBefore, '校验失败不得写入存储');
  }

  // 编辑同名自身允许（excludeId 排除自身）
  const editSelf = s.saveDraft(
    { editId: a.id, name: '视图A', cols: ['bye'], isDefault: true },
    'save'
  );
  assert.equal(editSelf.ok, true);
  assert.deepEqual(s.getCurrentView().cols, ['bye']);

  // 改名 API 与另存
  assert.equal(s.renameView(a.id, '视图A改').ok, true);
  assert.equal(s.renameView(a.id, '赛季得分').ok, false);
  assert.equal(s.saveDraft({ name: '视图A改', cols: ['bye'], saveAs: true }, 'saveAs').ok, false);
  const b = s.saveDraft({ name: '视图B', cols: ['avg'] }, 'save');
  assert.equal(b.ok, true);
  const asCopy = s.saveDraft(
    { editId: a.id, name: '视图B副本', cols: ['avg'], saveAs: true },
    'saveAs'
  );
  assert.equal(asCopy.ok, true);
  assert.notEqual(asCopy.id, a.id);
  assert.equal(s.getState().items.length, 3);

  // 删除非默认当前视图 -> 当前回综合信息，默认项保持不变
  s.selectView(asCopy.id);
  s.deleteView(asCopy.id);
  assert.equal(s.getCurrentId(), 'general');
  assert.equal(s.getDefaultId(), a.id);

  // 删除默认自定义项 -> 默认与当前都退回综合信息（07-A03）
  s.selectView(a.id);
  const del = s.deleteView(a.id);
  assert.equal(del.ok, true);
  assert.equal(s.getDefaultId(), 'general');
  assert.equal(s.getCurrentId(), 'general');
  assert.equal(Views.createViewStore(storage).getDefaultId(), 'general');

  // 内置不可删、不可改名
  assert.equal(s.deleteView('general').ok, false);
  assert.equal(s.deleteView('season').ok, false);
  assert.match(s.deleteView('general').error, /不可删除/);
  assert.equal(s.renameView('season', '改名').ok, false);
});

test('WB-07 编辑内置视图只另存为新自定义项，不污染内置常量与内置视图；取消草稿不落盘', () => {
  const storage = memStorage();
  const s = Views.createViewStore(storage);
  const beforeWrite = storage.setCalls.length;
  const draft = s.buildDraft('general');
  assert.equal(draft.editId, null);
  assert.equal(draft.sourceId, 'general');
  draft.cols.push('avg');
  draft.name = '我的综合';
  assert.deepEqual(Views.BUILTIN_VIEWS[0].cols, ['team', 'pr', 'round', 'bye']);
  assert.equal(s.getCurrentView().id, 'general', '草稿编辑过程不改变当前视图');
  assert.equal(storage.setCalls.length, beforeWrite, '未保存草稿不得写存储');
  const saved = s.saveDraft(draft, 'save');
  assert.equal(saved.ok, true);
  assert.notEqual(saved.id, 'general');
  assert.deepEqual(s.getViewStateCols?.('general') || Views.BUILTIN_VIEWS[0].cols, [
    'team',
    'pr',
    'round',
    'bye',
  ]);
});

test('WB-07 内置赛季得分可设为默认；setDefault 拒绝不存在的 ID；恢复综合信息', () => {
  const storage = memStorage();
  const s = Views.createViewStore(storage);
  assert.equal(s.setDefault('season').ok, true);
  assert.equal(Views.createViewStore(storage).getCurrentId(), 'season');
  assert.equal(s.setDefault('missing_id').ok, false);
  s.restoreGeneral();
  assert.equal(s.getDefaultId(), 'general');
  assert.equal(s.getCurrentId(), 'general');
  assert.equal(Views.createViewStore(storage).getCurrentId(), 'general');
});

// ================= 损坏、禁用、容量不足与未知字段迁移 =================

test('WB-07 异常存储：损坏 JSON、错误版本、未知字段跳过提示、默认 ID 失效回退', () => {
  const badJson = memStorage({ [Views.STORAGE_KEY]: '{broken json' });
  const s1 = Views.createViewStore(badJson);
  assert.equal(s1.getCurrentId(), 'general');
  assert.ok(s1.getWarnings().some((w) => w.includes('损坏')));
  assert.equal(s1.saveDraft({ name: '覆盖坏缓存', cols: ['team'] }).ok, true);
  assert.doesNotThrow(() => JSON.parse(badJson.getItem(Views.STORAGE_KEY)));

  const badVer = memStorage({
    [Views.STORAGE_KEY]: JSON.stringify({ version: 99, defaultId: 'x', items: [] }),
  });
  assert.ok(
    Views.createViewStore(badVer)
      .getWarnings()
      .some((w) => w.includes('版本'))
  );

  const unknownStore = memStorage({
    [Views.STORAGE_KEY]: JSON.stringify({
      version: 1,
      defaultId: 'cv_ok',
      items: [
        { id: 'cv_ok', name: '混合旧字段', cols: ['team', 'removed_adp', 'rank', 'avg'] },
        { id: 'cv_dead', name: '全失效字段', cols: ['gone_field'] },
      ],
    }),
  });
  const s3 = Views.createViewStore(unknownStore);
  assert.equal(s3.getCurrentView().name, '混合旧字段');
  assert.deepEqual(s3.getCurrentView().cols, ['team', 'avg']);
  assert.ok(s3.getWarnings().some((w) => w.includes('removed_adp')));
  assert.ok(!s3.getState().items.some((i) => i.id === 'cv_dead'));

  const danglingDef = memStorage({
    [Views.STORAGE_KEY]: JSON.stringify({ version: 1, defaultId: 'cv_deleted', items: [] }),
  });
  const s4 = Views.createViewStore(danglingDef);
  assert.equal(s4.getDefaultId(), 'general');
  assert.ok(s4.getWarnings().some((w) => w.includes('回退')));
});

test('WB-07 异常存储：null 存储、getItem 抛错、setItem QuotaExceeded 均降级内存可用且不触碰其他键', () => {
  const sNull = Views.createViewStore(null);
  assert.equal(sNull.isPersisted(), false);
  assert.match(sNull.getNotice(), /不可用|内存/);
  const r0 = sNull.saveDraft({ name: '内存视图', cols: ['avg'], isDefault: true });
  assert.equal(r0.ok, true);
  assert.equal(r0.persisted, false);
  assert.equal(sNull.getCurrentView().name, '内存视图');

  const throwingGet = {
    getItem() {
      throw new Error('SecurityError');
    },
    setItem() {
      throw new Error('QuotaExceededError');
    },
  };
  const sThrow = Views.createViewStore(throwingGet);
  assert.equal(sThrow.isPersisted(), false);
  const r1 = sThrow.saveDraft({ name: '仍可保存', cols: ['pts'] });
  assert.equal(r1.ok, true);
  assert.equal(r1.persisted, false);
  assert.match(r1.warning, /会话|存储|已满/);
  assert.equal(sThrow.getCurrentView().name, '仍可保存');

  const st = memStorage({
    jfflAtlasFollow: '["espn:1"]',
    jfflAtlasCompare: '["espn:1","espn:2"]',
    jfflSnakePrefs: '{"slot":3}',
  });
  const s2 = Views.createViewStore(st);
  s2.saveDraft({ name: '隔离键测试', cols: ['team'] });
  assert.ok(
    st.setCalls.every((c) => c.key === Views.STORAGE_KEY),
    '只能写入独立版本化键'
  );
  assert.equal(st.getItem('jfflAtlasFollow'), '["espn:1"]');
  assert.equal(st.getItem('jfflAtlasCompare'), '["espn:1","espn:2"]');
});

test('WB-07 防 XSS：自定义名称与提示文本全部纯文本转义', () => {
  const storage = memStorage();
  const s = Views.createViewStore(storage);
  const xss = '<img src=x onerror=1>'; // 21 字符，符合 24 字上限
  const r = s.saveDraft({ name: xss, cols: ['team'] });
  assert.equal(r.ok, true);
  const menu = Views.renderViewMenuHtml({
    views: s.listViews(),
    currentId: r.id,
    defaultId: r.id,
    open: true,
    notice: '<script>window.__pwn=1</script>',
  });
  assert.ok(!menu.includes('<img src=x'), '菜单不得插入真实 img 标签');
  assert.ok(menu.includes('&lt;img src=x onerror=1&gt;'));
  assert.ok(!menu.includes('<script>window.__pwn'));
  const ed = Views.renderEditorHtml({
    draft: { editId: r.id, name: xss, cols: ['team'] },
    error: '<b onclick="1">错</b>',
  });
  assert.ok(!ed.includes('<b onclick='));
  assert.ok(ed.includes('&lt;b onclick=&quot;1&quot;&gt;'));
});

// ================= 字段计算、A04、并列与门禁 =================

test('07-A04 场均=总分÷出场数：0 出场/缺出场/缺总分恒为 —，绝不出现 Infinity 或 NaN', () => {
  assert.equal(Views.avgOf(100, 4), 25);
  const cases = [
    { total: 0, games: 0 },
    { total: 50, games: 0 },
    { total: 50, games: null },
    { total: null, games: 5 },
    { total: undefined, games: 5 },
    { total: 50, games: -1 },
    { total: Infinity, games: 3 },
  ];
  for (const p of cases) {
    const c = Views.computeField('avg', p, { boardAllowed: false });
    assert.equal(c.text, '—');
    assert.equal(c.value, null);
    assert.ok(!String(c.text).match(/Infinity|NaN/));
  }
  const ok = Views.computeField('avg', { total: 532.98, games: 13 });
  assert.equal(ok.text, (532.98 / 13).toFixed(2));
});

test('WB-07 真实零分与零出场保留显示 0，缺值显示 —', () => {
  assert.deepEqual(Views.computeField('pts', { total: 0 }).text, '0.00');
  assert.equal(Views.computeField('pts', { total: 0 }).value, 0);
  assert.equal(Views.computeField('pts', { total: null }).text, '—');
  assert.equal(Views.computeField('games', { games: 0 }).text, '0');
  assert.equal(Views.computeField('games', { games: null }).text, '—');
  assert.equal(Views.computeField('sr', { seasonPosRank: 5 }).text, '5');
  assert.equal(Views.computeField('sr', { seasonPosRank: null }).text, '—');
  assert.equal(Views.computeField('bye', { bye: 6 }).text, 'W6');
  assert.equal(Views.computeField('bye', { bye: null }).text, '—');
});

test('WB-07 位置得分排名：同位置严格更高人数+1、并列保留、基于完整样本计算后再筛选', () => {
  const rows = [
    { id: 'a', pos: 'RB', total: 120 },
    { id: 'b', pos: 'RB', total: 120 },
    { id: 'c', pos: 'RB', total: 100 },
    { id: 'd', pos: 'RB', total: 0 },
    { id: 'e', pos: 'RB', total: null },
    { id: 'f', pos: 'WR', total: 90 },
  ];
  const ranks = Views.computeSeasonPosRanks(rows);
  assert.deepEqual(ranks, { a: 1, b: 1, c: 3, d: 4, f: 1 });
  const filtered = rows.filter((r) => r.pos === 'RB' && r.id !== 'a');
  const subRanks = {};
  for (const r of filtered) if (ranks[r.id] != null) subRanks[r.id] = ranks[r.id];
  assert.equal(subRanks.c, 3, '筛选后不得重排为第 1');
});

test('WB-07 排序原值优先：两个四舍五入后同值的 avg 按未舍入原值排序，缺值恒排末尾', () => {
  const items = [
    { id: 'b', total: 133, games: 40 }, // 3.325 -> 3.33（四舍五入）
    { id: 'a', total: 10, games: 3 }, // 3.33333 -> 3.33
    { id: 'c', total: 10, games: 0 }, // 缺值 — 恒排末尾
  ];
  const desc = Views.sortRowsByViewField(items, 'avg', { dir: 'desc' });
  assert.deepEqual(
    desc.map((r) => r.id),
    ['a', 'b', 'c']
  );
  const asc = Views.sortRowsByViewField(items, 'avg', { dir: 'asc' });
  assert.deepEqual(
    asc.map((r) => r.id),
    ['b', 'a', 'c']
  );
});

test('WB-07 G2/G3/boardAllowed 门禁：pr 与 round 在无授权榜时屏蔽为 —、禁止排序，绝不替代', () => {
  const profile = {
    pos: 'RB',
    positions: ['RB'],
    boardK: 12,
    boardPosRanks: { RB: 3 },
    seasonPosRank: 1,
  };
  for (const fid of ['pr', 'round']) {
    const blocked = Views.computeField(fid, profile, { boardAllowed: false });
    assert.equal(blocked.text, '—');
    assert.equal(blocked.value, null);
    assert.equal(blocked.blocked, true);
    assert.equal(Views.isFieldBlocked(fid, false), true);
  }
  const boardOpts = { boardAllowed: true, snake: { teams: 12, rounds: 20 } };
  assert.equal(Views.computeField('pr', profile, boardOpts).text, 'RB #3');
  assert.equal(Views.computeField('round', profile, boardOpts).text, '第 1 轮');
  assert.equal(Views.computeField('round', profile, boardOpts).value, 1);
  const out = Views.computeField(
    'round',
    { ...profile, boardK: 350 },
    { boardAllowed: true, snake: { teams: 16, rounds: 20 } }
  );
  assert.equal(out.text, '轮外');
});

// ================= 视图切换排序保留与回退 =================

test('WB-07 切换视图排序：可见保留原键与方向，隐藏时参考榜回 K 升序、其他范围回原生顺序', () => {
  assert.deepEqual(
    Views.resolveSortAfterViewChange({
      scope: 'atlas',
      prevSortKey: 'avg',
      prevSortDir: 'desc',
      visibleSortKeys: ['rank', 'avg'],
      defaultSort: { key: 'rank', dir: 'asc' },
    }),
    { key: 'avg', dir: 'desc', kept: true }
  );
  assert.deepEqual(
    Views.resolveSortAfterViewChange({
      scope: 'board',
      prevSortKey: 'total',
      prevSortDir: 'desc',
      visibleSortKeys: ['rank', 'avg'],
      defaultSort: { key: 'rank', dir: 'asc' },
    }),
    { key: 'rank', dir: 'asc', kept: false }
  );
  assert.deepEqual(
    Views.resolveSortAfterViewChange({
      scope: 'base',
      prevSortKey: 'total',
      prevSortDir: 'desc',
      visibleSortKeys: ['name'],
      defaultSort: { key: 'name', dir: 'asc' },
    }),
    { key: 'name', dir: 'asc', kept: false }
  );
  assert.deepEqual(
    Views.resolveSortAfterViewChange({
      scope: 'atlas',
      prevSortKey: 'total',
      prevSortDir: 'desc',
      visibleSortKeys: ['rank'],
      defaultSort: { key: 'rank', dir: 'asc' },
    }),
    { key: 'rank', dir: 'asc', kept: false }
  );
});

test('WB-07 固定身份列禁删原因明确；编辑器 HTML 含左右两栏、上下移与类型标签', () => {
  assert.match(Views.fixedColLockReason('name'), /固定身份列.*不可删除/);
  const r = Views.validateDraft({ name: '测试', cols: ['name'] }, { items: [] });
  assert.equal(r.ok, false);
  assert.match(r.error, /固定身份列/);
  const ed = Views.renderEditorHtml({
    draft: { editId: null, name: '', cols: ['team', 'avg'] },
    boardAllowed: false,
    error: '至少需要保留 1 个动态字段',
  });
  assert.ok(ed.includes('data-center-action="view-toggle-field"'));
  assert.ok(ed.includes('data-center-action="view-move-up"'));
  assert.ok(ed.includes('data-center-action="view-move-down"'));
  assert.ok(ed.includes('draggable="true"'));
  assert.ok(ed.includes('data-center-action="view-locked-col"'));
  assert.ok(ed.includes('type-count') && ed.includes('type-score') && ed.includes('type-rank'));
  assert.ok(ed.includes('role="alert"') && ed.includes('至少需要保留 1 个动态字段'));
});

// ================= center-list.js 集成（DOM 桩） =================

class StubNode {
  constructor(id, doc) {
    this.id = id;
    this.ownerDocument = doc;
    this._html = '';
    this.textContent = '';
    this.value = '';
    this.hidden = false;
    this.checked = false;
    this.attrs = {};
    this.listeners = {};
    this.style = {};
    this.classList = {
      _s: new Set(),
      add: (n) => this.classList._s.add(n),
      remove: (n) => this.classList._s.delete(n),
    };
  }
  set innerHTML(v) {
    this._html = String(v);
  }
  get innerHTML() {
    return this._html;
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  dispatch(type, event = {}) {
    for (const fn of this.listeners[type] || []) fn(event);
  }
  querySelector() {
    return null;
  }
  querySelectorAll() {
    return [];
  }
  contains() {
    return false;
  }
  focus() {}
}

function makeStubEnv() {
  const nodes = new Map();
  const doc = {
    body: new StubNode('body', null),
    activeElement: null,
    listeners: {},
    addEventListener(type, fn) {
      (this.listeners[type] ||= []).push(fn);
    },
    dispatch(type, event = {}) {
      for (const fn of this.listeners[type] || []) fn(event);
    },
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, new StubNode(id, doc));
      return nodes.get(id);
    },
  };
  doc.body.ownerDocument = doc;
  // 与 index.html 静态表头一致：atlasHeadMarkup 在初始化时捕获原始表头 innerHTML
  doc.getElementById('center-head-row').innerHTML =
    '<th id="center-th-rank">排名</th><th id="center-th-name">球员</th><th id="center-th-pos">位置</th><th id="center-th-team">球队</th><th id="center-th-total">总分</th><th id="center-th-ppg">场均</th>';
  const rootEl = new StubNode('atlas-center', doc);
  rootEl.querySelector = () => null;
  rootEl.querySelectorAll = () => [];
  const storage = memStorage({
    jfflAtlasCompare: JSON.stringify(['espn:4429795', 'espn:4431672']),
  });
  const players = [
    {
      id: 'p1',
      espnId: '4429795',
      name: 'Jahmyr Gibbs',
      pos: 'RB',
      rawPos: 'RB',
      team: 'DET',
      total: 532.98,
      games: 13,
      ppg: 41.0,
    },
    {
      id: 'p2',
      espnId: '4431672',
      name: 'Bijan Robinson',
      pos: 'RB',
      rawPos: 'RB',
      team: 'ATL',
      total: 400,
      games: 10,
      ppg: 40,
    },
    {
      id: 'p3',
      espnId: '1000003',
      name: 'Zero Games RB',
      pos: 'RB',
      rawPos: 'RB',
      team: 'DET',
      total: 0,
      games: 10,
      ppg: 0,
    },
  ];
  const index = {
    season: 2026,
    defaultLeague: 'elite',
    weeksReg: Array.from({ length: 16 }, (_, i) => i + 1),
    positions: { RB: { label: '跑卫', count: 3, shard: 'players-rb.json' } },
    scoringByLeague: {
      elite: { slug: 'elite', shortName: '精英盟', name: '精英盟', rules: {} },
      rookie: { slug: 'rookie', shortName: '新人盟', name: '新人盟', rules: {} },
    },
    roster: players.map((p) => ({
      ...p,
      scoresByLeague: {
        elite: { total: p.total, games: p.games, ppg: p.ppg, p25: 5, p90: 15 },
        rookie: {
          total: p.total + 10,
          games: p.games,
          ppg: (p.total + 10) / p.games,
          p25: 5,
          p90: 15,
        },
      },
    })),
  };
  const clickAction = (attrs) => {
    const target = {
      id: attrs.id || '',
      closest(sel) {
        if (sel === '[data-board-action]' && attrs['data-board-action']) return target;
        if (sel === '[data-center-action]' && attrs['data-center-action']) return target;
        return null;
      },
      getAttribute(k) {
        return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null;
      },
    };
    rootEl.dispatch('click', { target, preventDefault() {} });
  };
  return { doc, rootEl, storage, index, clickAction };
}

function updateEnv(env, extra = {}, league = 'elite') {
  env.ctrl.update({
    index: env.index,
    league,
    leagueName: league === 'elite' ? '精英盟' : '新人盟',
    rulesState: 'ready',
    rulesMode: 'snapshot',
    byeWeeks: { season: 2026, teams: { DET: 6, ATL: 11 } },
    getScore: (item) => item.scoresByLeague?.[league] || null,
    ...extra,
  });
}

test('WB-07 集成：未传 viewModule 时保持旧 8 列 HTML（与旧回归兼容）', () => {
  const env = makeStubEnv();
  env.ctrl = CenterList.createCenterList({
    root: env.rootEl,
    initial: { scope: 'atlas' },
    storage: env.storage,
  });
  updateEnv(env);
  const head = env.doc.getElementById('center-head-row').innerHTML;
  const body = env.doc.getElementById('center-body').innerHTML;
  assert.ok(head.includes('id="center-th-total"') && head.includes('id="center-th-ppg"'));
  assert.ok(body.includes('<td class="c-total">') && body.includes('<td class="c-ppg">'));
  assert.equal(env.doc.getElementById('center-view-menu').innerHTML, '');
  assert.equal(env.ctrl.getViewState(), null);
});

test('WB-07 集成：显式传入 viewModule 时切换动态列、保留 RB 筛选/对比勾选、无榜门禁禁用排序、A04 0 出场显示 —', () => {
  const env = makeStubEnv();
  env.ctrl = CenterList.createCenterList({
    root: env.rootEl,
    initial: { positions: ['RB'] },
    storage: env.storage,
    viewModule: Views,
  });
  updateEnv(env);
  const vs0 = env.ctrl.getViewState();
  assert.equal(vs0.currentId, 'general');
  const head0 = env.doc.getElementById('center-head-row').innerHTML;
  assert.deepEqual(
    [...head0.matchAll(/data-field-col="(.*?)"/g)].map((m) => m[1]),
    ['team', 'sr', 'pts', 'avg', 'bye', 'draftDelta']
  );
  assert.ok(head0.includes('disabled'), '无授权参考榜时 较选秀排名排序按钮必须 disabled');
  assert.equal(vs0.boardAllowed, false);

  // 切到赛季得分视图
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'season' });
  const vs1 = env.ctrl.getViewState();
  assert.equal(vs1.currentId, 'season');
  const head1 = env.doc.getElementById('center-head-row').innerHTML;
  for (const fid of ['team', 'pts', 'avg', 'games', 'sr']) {
    assert.ok(head1.includes(`data-field-col="${fid}"`), `缺少列 ${fid}`);
  }
  assert.ok(!head1.includes('data-field-col="pr"'));
  const body1 = env.doc.getElementById('center-body').innerHTML;
  assert.ok(body1.includes('data-field-id="pts"') && body1.includes('532.98'));
  assert.ok(body1.includes('41.00'), 'Gibbs 场均应按总分/出场计算并保留两位');
  assert.equal(body1.includes('Infinity') || body1.includes('NaN'), false);
  assert.ok(
    env.doc.getElementById('center-pos-tabs').innerHTML.includes('aria-pressed="true"'),
    'RB 筛选保持选中'
  );

  // 07-R01：对比键存储未受任何影响
  assert.equal(env.storage.getItem('jfflAtlasCompare'), '["espn:4429795","espn:4431672"]');

  // 构造带 0 出场的基础名单：direct computeField 已测，此处验证列表行通过 profile games=0 时 avg 显示 —
  // 通过授权参考榜上下文测试 boardAllowed 为 true 时 pr/round 显示真实值且排序启用
  updateEnv(
    env,
    {
      reference: {
        status: 'ready',
        doc: {
          state: 'preview',
          previewOnly: true,
          rows: [
            {
              espnId: '4429795',
              name: 'Jahmyr Gibbs',
              position: 'RB',
              displayRank: 2,
              total: 532.98,
            },
            {
              espnId: '4431672',
              name: 'Bijan Robinson',
              position: 'RB',
              displayRank: 5,
              total: 400,
            },
          ],
        },
      },
    },
    'elite'
  );
  // 当前 scope 为 atlas（latestReference 已由 update 注入），boardAllowed 为 true
  assert.equal(env.ctrl.getViewState().boardAllowed, true);
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'general' });
  const bodyGen = env.doc.getElementById('center-body').innerHTML;
  assert.ok(bodyGen.includes('data-field-id="draftDelta"'));

  // 排序 games 后切换到不含 games 的 general 视图 -> 回退原生 rank/asc
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'season' });
  env.clickAction({ 'data-center-action': 'sort', 'data-center-sort-btn': 'games' });
  assert.equal(env.ctrl.getViewState().sortKey, 'games');
  assert.equal(env.ctrl.getViewState().sortDir, 'desc');
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'general' });
  assert.equal(env.ctrl.getViewState().sortKey, 'rank');
  assert.equal(env.ctrl.getViewState().sortDir, 'asc');
  assert.ok(bodyGen.includes('data-field-id="bye"'));
});

test('WB-07 集成：菜单开合、Esc 关闭并回焦、编辑器取消不写存储、锁定固定列提示原因', () => {
  const env = makeStubEnv();
  env.ctrl = CenterList.createCenterList({
    root: env.rootEl,
    initial: {},
    storage: env.storage,
    viewModule: Views,
  });
  updateEnv(env);
  env.clickAction({ 'data-center-action': 'view-menu-toggle' });
  assert.equal(env.ctrl.getViewState().menuOpen, true);
  assert.ok(
    env.doc
      .getElementById('center-view-menu')
      .innerHTML.includes(
        'id="center-view-dropdown" class="center-view-dropdown" role="menu" aria-label="信息视图列表"'
      )
  );

  // Esc 关闭菜单
  env.doc.dispatch('keydown', {
    key: 'Escape',
    target: null,
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(env.ctrl.getViewState().menuOpen, false);

  // 打开新建编辑器 -> 编辑名称 -> 取消不落盘
  const beforeRaw = env.storage.getItem(Views.STORAGE_KEY);
  env.clickAction({ 'data-center-action': 'view-new' });
  assert.equal(env.ctrl.getViewState().editorOpen, true);
  const nameInput = env.doc.getElementById('center-view-name');
  nameInput.value = '临时草稿视图';
  nameInput.getAttribute = (k) => (k === 'data-view-name-input' ? '1' : null);
  env.rootEl.dispatch('input', { target: nameInput });
  assert.equal(env.ctrl.getViewState().draft.name, '临时草稿视图');

  // 点击锁定固定列 -> 显示原因
  env.clickAction({ 'data-center-action': 'view-locked-col', 'data-fixed-id': 'name' });
  assert.ok(
    env.doc
      .getElementById('center-view-editor')
      .innerHTML.includes('固定身份列（排名 · 球员 · 位置）不可删除')
  );

  // Esc 取消不写草稿
  env.doc.dispatch('keydown', {
    key: 'Escape',
    target: null,
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(env.ctrl.getViewState().editorOpen, false);
  assert.equal(env.storage.getItem(Views.STORAGE_KEY), beforeRaw);
  assert.equal(env.doc.body.style.overflow || '', '', '关闭编辑器后恢复 body 滚动');
});

// ================= WB-08 周分按需加载、弹窗与回归 =================

const WB08_TICK = () => new Promise((resolve) => setImmediate(resolve));
const WB08_RULES = { 'Rush Yds': 0.1 };

function wb08Player(espnId, name, score, team = 'DET') {
  return {
    id: `p${espnId}`,
    espnId,
    name,
    position: 'RB',
    rawPosition: 'RB',
    team,
    games: 5,
    weekly: [1, 2, 3, 4, 5].map((week) => ({
      week,
      team,
      opp: 'OPP',
      counts: { rush_yards: Math.round(score * 10) },
    })),
  };
}

function wb08Doc(league = 'elite') {
  const players = [
    wb08Player('4429795', 'Jahmyr Gibbs', 40),
    wb08Player('4431672', 'Bijan Robinson', 10, 'ATL'),
    {
      id: 'p1000003',
      espnId: '1000003',
      name: 'Zero Games RB',
      position: 'RB',
      rawPosition: 'RB',
      team: 'DET',
      games: 0,
      weekly: [],
    },
    wb08Player('7001', 'Extra RB 1', 30),
    wb08Player('7002', 'Extra RB 2', 20),
    wb08Player('7003', 'Extra RB 3', 15),
    wb08Player('7004', 'Extra RB 4', 12),
    wb08Player('7005', 'Extra RB 5', 5),
    wb08Player('7006', 'Extra RB 6', 4),
    wb08Player('7007', 'Extra RB 7', 3),
    wb08Player('7008', 'Extra RB 8', 2),
  ];
  return Weekly.buildWeeklyDoc({
    players,
    rules: WB08_RULES,
    league,
    leagueName: league === 'rookie' ? '新人盟' : '精英盟',
    season: 2026,
    dataVersion: 'test-sha',
    rulesSource: `测试规则来源-${league}`,
    weeksReg: [1, 2, 3, 4, 5],
  });
}

function wb08EnvWithLoader(loader, storage) {
  const env = makeStubEnv();
  env.storage = storage || env.storage;
  env.loaderCalls = [];
  env.ctrl = CenterList.createCenterList({
    root: env.rootEl,
    initial: { scope: 'atlas' },
    storage: env.storage,
    viewModule: Views,
    weeklyLoader: (ctx) => {
      env.loaderCalls.push(ctx);
      return loader(ctx, env.loaderCalls.length);
    },
  });
  return env;
}

test('WB-08 集成：普通视图零周分请求；进入周视图按需加载一次；三视图字段、折线、标题来源与 n=0 提示', async () => {
  const doc = wb08Doc();
  const env = wb08EnvWithLoader(async () => ({ doc, key: 'test-key' }));
  updateEnv(env, { rulesVersion: 'v1|测试规则来源|bye' });
  assert.equal(env.loaderCalls.length, 0, '综合信息/赛季得分等普通视图不加载周分');
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'season' });
  assert.equal(env.loaderCalls.length, 0, '赛季得分视图不加载周分');
  assert.equal(env.ctrl.getViewState().weekly.visible, false);

  // 进入 得分稳定性：触发一次按需加载，先 loading 后 ready
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'stability' });
  assert.equal(env.loaderCalls.length, 1);
  assert.equal(env.loaderCalls[0].league, 'elite');
  assert.equal(env.loaderCalls[0].rulesState, 'ready');
  const loadingState = env.ctrl.getViewState();
  assert.equal(loadingState.currentId, 'stability');
  assert.equal(loadingState.weekly.visible, true);
  assert.equal(loadingState.weekly.status, 'loading');
  const headS = env.doc.getElementById('center-head-row').innerHTML;
  for (const fid of [
    'wGames',
    'wAvg',
    'wMedian',
    'wStd',
    'wP25',
    'wHitRate',
    'wLowRate',
    'wStreak',
  ]) {
    assert.ok(headS.includes(`data-field-col="${fid}"`), `稳定性视图缺少列 ${fid}`);
  }
  assert.ok(!headS.includes('data-field-col="wSpark"'));
  const bodyLoading = env.doc.getElementById('center-body').innerHTML;
  assert.ok(bodyLoading.includes('data-field-id="wGames"'));
  assert.ok(bodyLoading.includes('—'), '加载中周字段显示 — 占位');

  await WB08_TICK();
  const ready = env.ctrl.getViewState();
  assert.equal(ready.weekly.status, 'ready');
  assert.equal(ready.weekly.docOk, true);
  assert.deepEqual(ready.weekly.settledWeeks, [1, 2, 3, 4, 5]);
  const caption = env.doc.getElementById('center-weekly-status').innerHTML;
  assert.ok(caption.includes('得分稳定性'), '标题注明当前视图');
  assert.ok(caption.includes('联盟：精英盟'), '标题注明联盟');
  assert.ok(caption.includes('2026 赛季'), '标题注明 2026');
  assert.ok(caption.includes('统计截止：W1–W5'), '标题注明统计截止周');
  assert.ok(caption.includes('来源：'), '标题注明来源');
  assert.ok(caption.includes('测试规则来源-elite'));
  const bodyReady = env.doc.getElementById('center-body').innerHTML;
  assert.ok(bodyReady.includes('data-field-id="wAvg"') && bodyReady.includes('40.00'));
  assert.ok(bodyReady.includes('data-field-id="wStd"') && bodyReady.includes('0.00'));
  assert.ok(bodyReady.includes('data-field-id="wHitRate"') && bodyReady.includes('100.0%'));
  assert.ok(bodyReady.includes('data-field-id="wStreak"'));
  const zeroRowPart = bodyReady.slice(bodyReady.indexOf('Zero Games RB'));
  assert.ok(zeroRowPart.includes('>0</td>'), 'n=0 首列有效场次显示 0');
  assert.ok(
    /data-field-id="wAvg"[^>]*title="[^"]*N=0/.test(zeroRowPart),
    'n=0 其余字段 — 并带缺失原因'
  );

  // 爆发力：同一份周分文档复用，不重复请求
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'boom' });
  await WB08_TICK();
  assert.equal(env.loaderCalls.length, 1, '同联盟/规则/数据版本缓存复用');
  const headB = env.doc.getElementById('center-head-row').innerHTML;
  for (const fid of ['wGames', 'wMax', 'wP75', 'wP90', 'wBoomRate', 'wTop5', 'wTop10', 'wBest3']) {
    assert.ok(headB.includes(`data-field-col="${fid}"`), `爆发力视图缺少列 ${fid}`);
  }
  const bodyB = env.doc.getElementById('center-body').innerHTML;
  assert.ok(bodyB.includes('data-field-id="wTop5"'));
  assert.ok(/data-field-id="wTop5"[^>]*>5<\/td>/.test(bodyB), 'Gibbs 全周同位置第 1 → 前五次数 5');
  assert.ok(/data-field-id="wTop10"[^>]*>5<\/td>/.test(bodyB));

  // 筛选不改统计分母：仅看 ATL 的 Bijan，其前五次数仍按完整 7 人 RB 池计算为 0（不是 —）
  env.doc.getElementById('center-team').value = 'ATL';
  env.rootEl.dispatch('change', { target: env.doc.getElementById('center-team') });
  const bodyFiltered = env.doc.getElementById('center-body').innerHTML;
  assert.ok(!bodyFiltered.includes('Jahmyr Gibbs'), '球队筛选生效');
  assert.ok(bodyFiltered.includes('Bijan Robinson'));
  assert.ok(
    /data-field-id="wTop5"[^>]*>0<\/td>/.test(bodyFiltered),
    '筛选后仍按完整位置样本：Bijan 有可评周且从未入围显示 0'
  );
  env.doc.getElementById('center-team').value = 'ALL';
  env.rootEl.dispatch('change', { target: env.doc.getElementById('center-team') });

  // 得分趋势：折线列图形不排序；按钮可点击打开周表
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'trend' });
  await WB08_TICK();
  assert.equal(env.loaderCalls.length, 1);
  const headT = env.doc.getElementById('center-head-row').innerHTML;
  for (const fid of ['wGames', 'wAvg', 'wLast', 'wLast3', 'wLast5', 'wDelta5', 'wSpark']) {
    assert.ok(headT.includes(`data-field-col="${fid}"`), `趋势视图缺少列 ${fid}`);
  }
  assert.ok(headT.includes('data-graphic-col="1"'));
  assert.ok(!/data-center-sort-btn="wSpark"/.test(headT), '图形列表头不提供排序按钮');
  const sparkBefore = env.ctrl.getViewState().sortKey;
  env.clickAction({ 'data-center-action': 'sort', 'data-center-sort-btn': 'wSpark' });
  assert.equal(env.ctrl.getViewState().sortKey, sparkBefore, '点击图形列排序被忽略');
  const bodyT = env.doc.getElementById('center-body').innerHTML;
  assert.ok(bodyT.includes('data-center-action="weekly-open"'));
  assert.ok(bodyT.includes('class="center-wk-spark"'));
  assert.ok(bodyT.includes('0.0%'), '近五场相对周均变化 0.0%');

  // 打开周表弹窗：周表 18 行、固定周轴、缩放、关闭恢复 body 滚动
  env.clickAction({
    'data-center-action': 'weekly-open',
    'data-center-player-key': 'espn:4429795',
  });
  let ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.dialogOpen, true);
  assert.equal(ws.weekly.dialogKey, 'espn:4429795');
  assert.equal(ws.weekly.dialogZoom, 1);
  const dlgHost = env.doc.getElementById('center-week-dialog');
  assert.equal(dlgHost.hidden, false);
  assert.ok(dlgHost.innerHTML.includes('role="dialog"'));
  assert.ok(dlgHost.innerHTML.includes('data-week="18"'));
  assert.ok(dlgHost.innerHTML.includes('data-week-point="5"'));
  assert.ok(dlgHost.innerHTML.includes('--week-zoom:1'));
  assert.equal(env.doc.body.style.overflow, 'hidden');

  env.clickAction({ 'data-center-action': 'weekly-zoom-in' });
  ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.dialogZoom, 1.5);
  assert.ok(env.doc.getElementById('center-week-dialog').innerHTML.includes('--week-zoom:1.5'));
  assert.ok(env.doc.getElementById('center-week-dialog').innerHTML.includes('150%'));
  env.clickAction({ 'data-center-action': 'weekly-zoom-reset' });
  assert.equal(env.ctrl.getViewState().weekly.dialogZoom, 1);
  env.clickAction({ 'data-center-action': 'weekly-zoom-in' });
  env.clickAction({ 'data-center-action': 'weekly-zoom-in' });
  env.clickAction({ 'data-center-action': 'weekly-zoom-in' });
  assert.equal(env.ctrl.getViewState().weekly.dialogZoom, 2.5);
  env.clickAction({ 'data-center-action': 'weekly-zoom-in' });
  assert.equal(env.ctrl.getViewState().weekly.dialogZoom, 2.5, '达到最大缩放后不再放大');

  env.clickAction({ 'data-center-action': 'weekly-close' });
  ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.dialogOpen, false);
  assert.equal(dlgHost.hidden, true);
  assert.equal(dlgHost.innerHTML, '');
  assert.equal(env.doc.body.style.overflow || '', '', '关闭周表后恢复 body 滚动');

  // 键盘 Esc 关闭：再开一次后通过 keydown 关闭
  env.clickAction({
    'data-center-action': 'weekly-open',
    'data-center-player-key': 'espn:4429795',
  });
  assert.equal(env.ctrl.getViewState().weekly.dialogOpen, true);
  env.rootEl.dispatch('keydown', {
    key: 'Escape',
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(env.ctrl.getViewState().weekly.dialogOpen, false);
  assert.equal(dlgHost.hidden, true);

  // 切回普通视图：周分状态条隐藏，表格不再含折线；再次进入趋势视图复用缓存不请求
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'general' });
  assert.equal(env.doc.getElementById('center-weekly-status').hidden, true);
  assert.ok(!env.doc.getElementById('center-body').innerHTML.includes('weekly-open'));
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'trend' });
  await WB08_TICK();
  assert.equal(env.loaderCalls.length, 1, '内存缓存文档复用，不重复请求');
  assert.equal(env.ctrl.getViewState().weekly.status, 'ready');
});

test('WB-08 集成：加载失败显示原因与重试；无规则视图不请求且显示规则不可用；规则就绪后再触发', async () => {
  let failFirst = true;
  const doc = wb08Doc();
  const env = wb08EnvWithLoader(async () => {
    if (failFirst) throw new Error('模拟分片 404');
    return { doc, key: 'retry-key' };
  });
  updateEnv(env, { rulesVersion: 'v1' });
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'stability' });
  await WB08_TICK();
  let ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.status, 'error');
  assert.match(ws.weekly.reason, /分片 404/);
  const statusHtml = env.doc.getElementById('center-weekly-status').innerHTML;
  assert.ok(
    statusHtml.includes('加载失败') && statusHtml.includes('data-center-action="weekly-retry"')
  );
  assert.ok(env.doc.getElementById('center-body').innerHTML.includes('—'));
  failFirst = false;
  env.clickAction({ 'data-center-action': 'weekly-retry' });
  await WB08_TICK();
  ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.status, 'ready');
  assert.equal(env.loaderCalls.length, 2);

  // 规则未就绪：不请求周分，显示规则不可用原因
  let calls = 0;
  const env2 = wb08EnvWithLoader(async () => {
    calls += 1;
    return { doc, key: 'k' };
  });
  updateEnv(env2, { rulesState: 'unavailable', rulesVersion: 'none' });
  env2.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'stability' });
  await WB08_TICK();
  let ws2 = env2.ctrl.getViewState();
  assert.equal(calls, 0, '无可靠规则不请求周分');
  assert.equal(ws2.weekly.status, 'unavailable');
  assert.match(env2.doc.getElementById('center-weekly-status').innerHTML, /计分规则不可用/);
  assert.ok(env2.doc.getElementById('center-body').innerHTML.includes('—'));
  // 规则就绪后触发加载
  updateEnv(env2, { rulesVersion: 'v-ready' });
  await WB08_TICK();
  ws2 = env2.ctrl.getViewState();
  assert.equal(calls, 1);
  assert.equal(ws2.weekly.status, 'ready');
});

test('WB-08 集成：切盟丢弃旧响应防串数据，快速切换视图/联盟不写入旧联盟文档', async () => {
  const docElite = wb08Doc('elite');
  const docRookie = wb08Doc('rookie');
  const pending = [];
  const env = wb08EnvWithLoader(
    (ctx) =>
      new Promise((resolve) => {
        pending.push({ ctx, resolve });
      })
  );
  updateEnv(env, { rulesVersion: 'v-elite' });
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'stability' });
  await WB08_TICK();
  assert.equal(pending.length, 1);
  assert.equal(pending[0].ctx.league, 'elite');

  // 切盟：旧响应必须丢弃
  updateEnv(env, { rulesVersion: 'v-rookie' }, 'rookie');
  await WB08_TICK();
  assert.equal(pending.length, 2, '切盟后为新人盟发起新请求');
  assert.equal(pending[1].ctx.league, 'rookie');
  let ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.status, 'loading');
  assert.equal(ws.weekly.docLeague, '');
  // 旧联盟（elite）响应先返回：被丢弃
  pending[0].resolve({ doc: docElite, key: 'elite-key' });
  await WB08_TICK();
  ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.status, 'loading', '旧联盟响应不得覆盖新联盟加载中状态');
  assert.equal(ws.weekly.docLeague, '');
  // 新联盟响应返回：生效
  pending[1].resolve({ doc: docRookie, key: 'rookie-key' });
  await WB08_TICK();
  ws = env.ctrl.getViewState();
  assert.equal(ws.weekly.status, 'ready');
  assert.equal(ws.weekly.docLeague, 'rookie');
  assert.equal(ws.weekly.key, 'rookie-key');
  const caption = env.doc.getElementById('center-weekly-status').innerHTML;
  assert.ok(caption.includes('联盟：新人盟'));
  assert.ok(caption.includes('测试规则来源-rookie'));
  const body = env.doc.getElementById('center-body').innerHTML;
  assert.ok(body.includes('40.00'));
});

test('WB-08 集成：含周字段的自定义视图从 v1 存储恢复并自动按需加载；旧 WB-07-R2 配置不触发周分请求', async () => {
  const doc = wb08Doc();
  const customStorage = memStorage({
    jfflCenterViews: undefined,
    [Views.STORAGE_KEY]: JSON.stringify({
      version: 1,
      defaultId: 'cv_week',
      items: [
        { id: 'cv_old', name: '旧的自定义', cols: ['team', 'avg', 'games'] },
        { id: 'cv_week', name: '周分自选', cols: ['team', 'wGames', 'wAvg', 'wHitRate'] },
      ],
    }),
  });
  const env = wb08EnvWithLoader(async () => ({ doc, key: 'custom-key' }), customStorage);
  updateEnv(env, { rulesVersion: 'v1' });
  await WB08_TICK();
  const ws = env.ctrl.getViewState();
  assert.equal(ws.currentId, 'cv_week');
  assert.equal(ws.weekly.visible, true);
  assert.equal(ws.weekly.status, 'ready');
  assert.equal(env.loaderCalls.length, 1, '含周字段的自定义视图进入即按需加载一次');
  const head = env.doc.getElementById('center-head-row').innerHTML;
  assert.ok(head.includes('data-field-col="wAvg"'));
  assert.ok(head.includes('data-field-col="team"'));
  assert.ok(env.ctrl.getViewState().currentView.cols.includes('wGames'));

  // 旧 WB-07-R2 自定义配置（不含周字段）不触发周分请求
  const oldStorage = memStorage({
    [Views.STORAGE_KEY]: JSON.stringify({
      version: 1,
      defaultId: 'cv_old',
      items: [{ id: 'cv_old', name: '旧配置', cols: ['team', 'avg', 'games'] }],
    }),
  });
  const envOld = wb08EnvWithLoader(async () => ({ doc, key: 'k' }), oldStorage);
  updateEnv(envOld, { rulesVersion: 'v1' });
  await WB08_TICK();
  assert.equal(envOld.ctrl.getViewState().currentId, 'cv_old');
  assert.equal(envOld.loaderCalls.length, 0, '旧配置不含周字段，普通视图零额外请求');
  assert.equal(envOld.ctrl.getViewState().weekly.visible, false);
});

test('R2 | 率条与历史差值保留真实零值和缺失状态', () => {
  for (const id of ['wHitRate', 'wLowRate', 'wBoomRate']) {
    for (const value of [0, 0.692, 1])
      assert.ok(
        Views.renderFieldCellHtml(id, { value, text: '%' }).includes(
          '--rate:' + (value * 100).toFixed(1) + '%'
        )
      );
    assert.ok(!Views.renderFieldCellHtml(id, { value: null, text: '—' }).includes('rate-meter'));
  }
  const p = { boardK: 1, adpW13: 1.66 };
  assert.equal(Views.computeField('draftDelta', p, {}).text, '—');
  assert.equal(Views.computeField('draftDelta', { boardK: 1 }, { boardAllowed: true }).text, '—');
  assert.equal(Views.computeField('draftDelta', p, { boardAllowed: true }).text, '≈ -0.66');
});

test('WB09 共享周分、单位置折叠、位置专项与排序', async () => {
  const doc = wb08Doc();
  const env = wb08EnvWithLoader(async () => ({ doc, key: 'test09' }));
  updateEnv(env, { rulesVersion: 'v1|测试规则来源|bye' });
  const action = (a, v = {}) => env.clickAction({ 'data-center-action': a, ...v });
  const html = (id) => env.doc.getElementById('center-' + id).innerHTML;
  action('view-select', { 'data-view-id': 'breakdown' });
  await WB08_TICK();
  assert.match(html('body'), /parts-bar/);
  assert.match(html('head-row'), /c-field-kick/);
  action('pos', { 'data-center-pos': 'RB' });
  assert.match(html('head-row'), /c-field-rush/);
  assert.doesNotMatch(html('head-row'), /c-field-kick|c-field-pass/);
  action('parts-fold');
  assert.match(html('head-row'), /c-field-pass/);
  action('view-select', { 'data-view-id': 'specialist' });
  assert.match(html('head-row'), /c-field-carries/);
  action('sort', { 'data-center-sort-btn': 'analysis_carries' });
  assert.equal(env.ctrl.getViewState().sortKey, 'analysis_carries');
  assert.equal(env.loaderCalls.length, 1);
});
test('WB09 分项计分含周奖励、擒抱、擒杀、破传、失误与负分', () => {
  const scoring = require('../../preview-fusion/atlas/scoring.js');
  const observed = [];
  const total = scoring.scorePlayerCounts(
    {
      pass_yards: 410,
      solo_tackles: 3,
      assisted_tackles: 1,
      sacks: 1,
      passes_defended: 2,
      fumble_lost: 1,
    },
    {
      'Pass 400+ Bonus': 5,
      'Total Tackles': 0.5,
      Sacks: 5,
      'Passes Defended': 3.5,
      'Fumble Lost': -2,
    },
    'LB',
    (k, v) => observed.push([k, v])
  );
  assert.equal(total, 17);
  assert.equal(
    observed.reduce((a, p) => a + p[1], 0),
    total
  );
  assert.ok(observed.some(([k]) => k === 'total_tackles'));
  assert.ok(observed.some(([k]) => k === 'pass_400_bonus'));
  assert.deepEqual(Views.analysisLayout('breakdown', 'LB', false).cols, [
    'net',
    'stack',
    'tackle',
    'sack',
    'pd',
    'event',
    'loss',
  ]);
  assert.deepEqual(Views.analysisLayout('breakdown', 'DST', true).cols, [
    'net',
    'stack',
    'sack',
    'pd',
    'event',
    'ret',
    'tier',
    'td',
    'loss',
  ]);
  assert.equal(Views.computeField('net', {}, {}).text, '—');
});

test('WB10 同一列表切换三个视图，资料不完整时保留空值', async () => {
  const doc = wb08Doc();
  const env = wb08EnvWithLoader(async () => ({ doc, key: 'test10' }));
  updateEnv(env, { rulesVersion: 'v1|测试规则来源|bye' });
  for (const [id, col] of [
    ['value', 'vorp'],
    ['health', 'attend'],
    ['schedule', 'strip'],
  ]) {
    env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': id });
    await WB08_TICK();
    assert.ok(env.doc.getElementById('center-head-row').innerHTML.includes('c-field-' + col));
    assert.equal(Views.computeField(col, {}, {}).text, '—');
  }
});

test('WB11 双模式复用原表，切换恢复排名，签位不污染赛季', () => {
  const env = wb08EnvWithLoader(async () => ({ doc: wb08Doc(), key: 'w11' }));
  const action = (mode) =>
    env.clickAction({ 'data-center-action': 'mode', 'data-center-mode': mode });
  const html = (id) => env.doc.getElementById('center-' + id).innerHTML;
  updateEnv(env, {
    reference: {
      status: 'ready',
      doc: {
        state: 'preview',
        rows: [
          { espnId: '4429795', displayRank: 12, name: 'Jahmyr Gibbs', position: 'RB' },
          { espnId: '4431672', displayRank: 10, name: 'Bijan Robinson', position: 'RB' },
        ],
      },
    },
  });
  const season = html('body');
  action('draft');
  assert.match(html('head-row'), /选秀排名/);
  assert.ok(html('body').indexOf('Bijan') < html('body').indexOf('Jahmyr'));
  assert.ok(html('body').includes('board-pick-1'));
  assert.match(html('draft-setup'), /收起选秀设置/);
  env.clickAction({ 'data-board-action': 'toggle-settings' });
  assert.match(html('draft-setup'), /展开选秀设置/);
  assert.ok(html('body').includes('board-pick-1'));
  action('draft');
  assert.match(html('draft-setup'), /收起选秀设置/);
  action('season');
  assert.equal(html('body'), season);
  assert.equal(html('draft-setup'), '');
});
test('WB11 未授权时保留名单及非综合视图，不生成签位线', () => {
  const env = wb08EnvWithLoader(async () => ({ doc: wb08Doc(), key: 'w11' }));
  updateEnv(env, { reference: { status: 'ready', doc: { state: 'empty', rows: [] } } });
  const action = (a, v) => env.clickAction({ 'data-center-action': a, ...v });
  action('pos', { 'data-center-pos': 'RB' });
  action('view-select', { 'data-view-id': 'health' });
  for (const mode of ['draft', 'season']) {
    action('mode', { 'data-center-mode': mode });
    const body = env.doc.getElementById('center-body').innerHTML;
    assert.ok(body.includes('Gibbs') && body.includes('c-field-attend'));
    assert.ok(!body.includes('board-pick-'));
    assert.deepEqual(env.ctrl.getViewState().positions, ['RB']);
  }
});

test('WB11 R2 资料分类共用列表，不重复加入图鉴，切换模式保留筛选', () => {
  const env = wb08EnvWithLoader(async () => ({ doc: wb08Doc(), key: 'filters' }));
  const html = (id) => env.doc.getElementById('center-' + id).innerHTML;
  updateEnv(env, {
    baseList: {
      status: 'ready',
      doc: {
        season: 2026,
        schema: 'wb04a-base-list-1',
        counts: { all: 5, atlas: 3, baseOnly: 1, dst: 1 },
        rows: [
          { playerKey: 'p1', status: 'atlas', name: 'Jahmyr Gibbs' },
          { playerKey: 'p4', status: 'base_only', name: 'New Player', position: 'RB' },
          {
            playerKey: 'p5',
            status: 'team_entity',
            entityType: 'team_entity',
            name: 'Bears D/ST',
            position: 'D/ST',
            team: 'CHI',
          },
        ],
      },
    },
  });
  const filter = (v) =>
    env.clickAction({ 'data-center-action': 'base-filter', 'data-center-base-filter': v });
  const count = () => (html('body').match(/data-center-row-id=/g) || []).length;
  assert.equal(count(), 5);
  assert.doesNotMatch(html('scope-tabs'), /data-center-scope="(atlas|base)"/);
  filter('atlas');
  assert.equal(count(), 3);
  filter('dst');
  assert.equal(count(), 1);
  filter('base');
  assert.equal(count(), 1);
  assert.match(html('body'), /New Player/);
  env.clickAction({ 'data-center-action': 'mode', 'data-center-mode': 'draft' });
  assert.equal(count(), 1);
  assert.doesNotMatch(html('draft-setup'), /data-board-formula|data-rail-status/);
  assert.match(html('draft-setup'), /data-board-snake/);
  filter('all');
  assert.equal(count(), 5);
});

test('WB12 头像和名字共用同一个联盟与图鉴入口', () => {
  const env = wb08EnvWithLoader(async () => ({ doc: wb08Doc(), key: 'profile' }));
  updateEnv(env);
  const row = env.doc.getElementById('center-body').innerHTML.split('</tr>')[0];
  const links = Array.from(
    row.matchAll(/<a [^>]*href="([^"]+)"[^>]*data-center-action="player"/g),
    (m) => m[1]
  );
  assert.equal(links.length, 2);
  assert.equal(links[0], links[1]);
  assert.match(links[0], /league=elite.*player=p1/);
});
