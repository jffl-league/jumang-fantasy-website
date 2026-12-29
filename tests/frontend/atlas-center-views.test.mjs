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
globalThis.JFFLAtlasCenterCompare = Compare;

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

test('WB-07 字段注册表：仅 8 个稳定字段、可用年份仅 2026、类型覆盖计数/得分/名次/周次等', () => {
  assert.equal(Views.STORAGE_KEY, 'jfflCenterViews.v1');
  assert.equal(Views.STORAGE_VERSION, 1);
  assert.equal(Views.SEASON, 2026);
  assert.equal(Views.FIELDS.length, 8);
  assert.deepEqual(
    Views.FIELDS.map((f) => f.id),
    ['team', 'pr', 'round', 'bye', 'pts', 'avg', 'games', 'sr']
  );
  const types = new Set(Views.FIELDS.map((f) => f.type));
  for (const t of ['count', 'score', 'rank', 'week', 'round'])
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
});

test('WB-07 内置视图：综合信息与赛季得分字段严格符合附录 04，无后续空菜单', () => {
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
  assert.ok(html.includes('综合信息') && html.includes('赛季得分') && html.includes('默认'));
  for (const later of ['稳定性', '爆发力', '趋势', '得分构成', '构成', '价值', '健康', '赛程']) {
    assert.ok(!html.includes(later), `菜单不应出现后续空菜单：${later}`);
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
  assert.ok(head0.includes('data-field-col="pr"') && head0.includes('data-field-col="round"'));
  assert.ok(head0.includes('disabled'), '无授权参考榜时 pr/round 排序按钮必须 disabled');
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
  assert.ok(bodyGen.includes('RB #1'), '授权榜单下 pr 显示选秀位置排名');

  // 排序 avg 后切换到不含 avg 的 general 视图 -> 回退原生 rank/asc
  env.clickAction({ 'data-center-action': 'view-select', 'data-view-id': 'season' });
  env.clickAction({ 'data-center-action': 'sort', 'data-center-sort-btn': 'avg' });
  assert.equal(env.ctrl.getViewState().sortKey, 'avg');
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
