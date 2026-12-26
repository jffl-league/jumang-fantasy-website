#!/usr/bin/env node
// 管理员本地只读校准入口：对比「源联盟油猴完整可见种子」与「网站导出候选」。
// 只读输入 JSON，仅写出审计报告；不修改任何网站配置、不请求 ESPN、不携带凭据。
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const isMain = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;

const FORBIDDEN = /\b(swid|espn_s2|cookie|members?|token|password|authorization)\b/i;
const FIELDS = ['points', 'enabled', 'per', 'unit', 'options', 'condition', 'code', 'subject'];

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (!token.startsWith('--')) continue;
    const [key, inline] = token.slice(2).split('=', 2);
    args[key] = inline ?? argv[++i] ?? '';
  }
  return args;
}
function fail(message) {
  throw Error(message);
}
export function loadSeed(file, label) {
  const text = readFileSync(file, 'utf8');
  if (FORBIDDEN.test(text)) fail(label + ' 含疑似凭据或成员字段，已拒绝读取');
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    fail(label + ' 不是合法 JSON');
  }
  if (doc?.format !== 'JFFL-Seed' || doc?.version !== 1) fail(label + ' 不是 JFFL-Seed V1');
  if (doc?.dictionaryVersion !== '0.2.1') fail(label + ' 字典版本不匹配 0.2.1');
  if (doc?.source !== 'ESPN' || doc?.sport !== 'NFL') fail(label + ' 来源/运动类型不符');
  if (!Array.isArray(doc.rules) || !doc.rules.length) fail(label + ' 缺少规则行');
  if (!Array.isArray(doc.modes)) fail(label + ' 缺少位置模式');
  return doc;
}
function indexRows(doc, label) {
  const map = new Map();
  for (const row of doc.rules) {
    if (!row || typeof row.group !== 'string' || typeof row.key !== 'string' || typeof row.scope !== 'string')
      fail(label + ' 存在缺少 group/key/scope 的规则行');
    const id = [row.group, row.key, row.scope].join('|');
    if (map.has(id)) fail(label + ' 存在重复 group|key|scope: ' + id);
    map.set(id, row);
  }
  return map;
}
export function compareSeeds(source, candidate) {
  const srcRows = indexRows(source, '源种子');
  const candRows = indexRows(candidate, '候选种子');
  const modeSrc = new Map(source.modes.map((m) => [m.group, m.value]));
  const modeCand = new Map(candidate.modes.map((m) => [m.group, m.value]));
  const modeConflicts = [];
  for (const group of new Set([...modeSrc.keys(), ...modeCand.keys()])) {
    if (modeSrc.get(group) !== modeCand.get(group))
      modeConflicts.push({ group, source: modeSrc.get(group) ?? null, candidate: modeCand.get(group) ?? null });
  }
  const conflictGroups = new Set(modeConflicts.map((m) => m.group));
  const rows = [];
  const counts = {
    相同: 0,
    明确差异: 0,
    仅参考: 0,
    仅候选: 0,
    组级冲突: 0,
    仅选项不同: 0,
    源未覆盖: 0,
    目标未读取: 0,
    当前可执行: 0,
  };
  const ids = [...new Set([...srcRows.keys(), ...candRows.keys()])].sort();
  for (const id of ids) {
    const a = srcRows.get(id);
    const b = candRows.get(id);
    const [group, key, scope] = id.split('|');
    if (!a) {
      rows.push({ type: '仅候选', group, key, scope, impact: '目标未读取', candidate: b });
      counts.仅候选++;
      counts.目标未读取++;
      continue;
    }
    if (!b) {
      rows.push({ type: '仅参考', group, key, scope, impact: '源未覆盖', source: a });
      counts.仅参考++;
      counts.源未覆盖++;
      continue;
    }
    const diffs = FIELDS.filter((f) => JSON.stringify(a[f]) !== JSON.stringify(b[f])).map((f) => ({
      field: f,
      source: a[f],
      candidate: b[f],
    }));
    let type = '相同';
    if (conflictGroups.has(group)) type = '组级冲突';
    else if (diffs.length) type = diffs.every((d) => d.field === 'options') ? '仅选项不同' : '明确差异';
    counts[type]++;
    if (type === '相同') counts.当前可执行++;
    const impact =
      type === '组级冲突'
        ? '组级模式冲突，禁止批量写入'
        : type === '相同'
          ? '结构一致'
          : type === '仅选项不同'
            ? '仅计量选项不同'
            : '分值/启停/计量/条件冲突，不静默覆盖';
    rows.push({ type, group, key, scope, impact, diffs, source: a, candidate: b });
  }
  return { counts, modeConflicts, rows };
}
function selfTest() {
  const base = {
    format: 'JFFL-Seed',
    version: 1,
    dictionaryVersion: '0.2.1',
    source: 'ESPN',
    sport: 'NFL',
    modes: [{ group: 'Passing', value: 'Same for All Positions' }],
  };
  const row = (points, options = []) => ({
    key: 'pass.py',
    group: 'Passing',
    code: 'PY',
    subject: 'pass',
    scope: 'ALL',
    unit: 'yard',
    per: 1,
    condition: null,
    options,
    points,
    enabled: points !== 0,
  });
  const a = { ...base, rules: [row(0.08, ['1']), { ...row(0), key: 'dst.tk', group: 'D/ST' }] };
  const b = {
    ...base,
    rules: [row(0.08, []), { ...row(0), key: 'dst.tk', group: 'D/ST' }, { ...row(6), key: 'pass.ptd' }],
  };
  const out = compareSeeds(a, b);
  if (out.counts.相同 !== 1 || out.counts.仅选项不同 !== 1 || out.counts.仅候选 !== 1)
    fail('self-test 分类失败');
  console.log('CALIBRATE_SELF_TEST_OK', JSON.stringify(out.counts));
}
if (isMain) {
  if (process.argv.includes('--self-test')) {
    selfTest();
  } else {
    const args = parseArgs(process.argv.slice(2));
    if (!args.source || !args.candidate || !args.league || !args.season || !args.confirm)
      fail('用法: calibrate.mjs --source <源种子.json> --candidate <候选种子.json> --league <slug> --season <赛季> --confirm <人工核实说明> --out <报告.json>');
    if (!/^\d{4}$/.test(String(args.season))) fail('赛季需为 4 位年份');
    const source = loadSeed(args.source, '源种子');
    const candidate = loadSeed(args.candidate, '候选种子');
    const result = compareSeeds(source, candidate);
    const report = {
      mode: 'READ_ONLY_CALIBRATION',
      manualIdentity: {
        leagueSlug: args.league,
        season: args.season,
        note: args.confirm,
        verifiedBy: '管理员人工核实（种子文件本身不提供可信联盟 ID）',
      },
      sourceFile: args.source,
      candidateFile: args.candidate,
      sourceMeta: source.meta,
      candidateMeta: candidate.meta,
      counts: result.counts,
      modeConflicts: result.modeConflicts,
      rows: result.rows,
      note: '仅作本地只读审计；不自动覆盖网站配置，不预估目标 ESPN 控件可写数量。',
    };
    const out = args.out || 'output/seed_export/calibration-report.json';
    writeFileSync(out, JSON.stringify(report, null, 2) + '\n', 'utf8');
    console.log('CALIBRATE_DONE', out, JSON.stringify(result.counts));
  }
}
