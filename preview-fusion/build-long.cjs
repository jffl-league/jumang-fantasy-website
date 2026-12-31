/*
 * build-long.cjs —— 周数据同步后的长图增量构建入口（幂等）
 *
 * 设计目标：
 *   1. 零开销空闲：7 个数据 JSON 指纹未变且成品 PNG 有效时，直接跳过，不启动 Chrome。
 *   2. 数据自洽才构建：校验 JSON 可解析、manifest 与 snapshot 匹配、赛季/周次一致。
 *      另含事件质量守卫：jumpEvents 中任何 category !== 'play' 即 BUILD_FAIL，阻断部署。
 *   3. 原子发布：新图先写临时文件并校验，通过后才替换正式 PNG。
 *   4. 版本号输出：写 build-info.json，供页面下载按钮做带版本号的缓存请求。
 *
 * 用法：
 *   node build-long.cjs [--root=项目根] [--force] [--dry-run] [--tz=Asia/Shanghai]
 * 退出码：
 *   0 = NO_CHANGE（无需构建）或 BUILT（已成功构建）/ DRY_RUN
 *   1 = 校验/事件质量守卫失败、构建失败或产物无效（均不部署）
 *
 * 约束（与项目历史决定一致）：
 *   - 不改动 preview-fusion/data/ 下任何 JSON；只读。
 *   - 不放行 104：本脚本只按现有数据渲染，不补造分数或曲线。
 *   - 不调用 openMatch / networkidle2 / html-to-image；生成完全交给 longreport.cjs。
 */
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const http = require('http');
const { spawn, execFileSync } = require('child_process');

const arg = (name) =>
  process.argv.find((a) => a.startsWith('--' + name + '='))?.slice(name.length + 3);
const FORCE = process.argv.includes('--force');
const DRY = process.argv.includes('--dry-run');
const PUBLISH_READY = process.argv.includes('--publish-ready');
const LEAGUE_SLUG = arg('league') || '';
const TZ = arg('tz') || 'Asia/Shanghai';
const ROOT = arg('root') || path.resolve(__dirname, '..');
function resolveDefaultLeague(rootDir) {
  try {
    const idxPath = path.join(rootDir, 'config', 'league.json');
    if (fs.existsSync(idxPath)) {
      const idx = JSON.parse(fs.readFileSync(idxPath, 'utf8'));
      if (typeof idx?.defaultLeague === 'string' && idx.defaultLeague.trim()) {
        return idx.defaultLeague.trim();
      }
    }
  } catch {
    /* ignore invalid index and fall back to elite */
  }
  return 'elite';
}
const DEFAULT_LEAGUE = resolveDefaultLeague(ROOT);
const IS_DEFAULT_LEAGUE = !LEAGUE_SLUG || LEAGUE_SLUG === DEFAULT_LEAGUE;
const SITE = path.join(ROOT, 'preview-fusion');
const SHARED_DATA = path.join(SITE, 'data');
const DATA = IS_DEFAULT_LEAGUE ? SHARED_DATA : path.join(SHARED_DATA, LEAGUE_SLUG);
const PNG = path.join(IS_DEFAULT_LEAGUE ? SITE : DATA, '周报长图.png');
const STATE_FILE = path.join(
  SITE,
  IS_DEFAULT_LEAGUE ? '.build-state.json' : `.build-state.${LEAGUE_SLUG}.json`
);
const INFO_FILE = path.join(IS_DEFAULT_LEAGUE ? SITE : DATA, 'build-info.json');
const TMP_PNG = path.join(IS_DEFAULT_LEAGUE ? SITE : DATA, '周报长图.building.png');
const HISTORY = IS_DEFAULT_LEAGUE
  ? path.join(SITE, '_build-history')
  : path.join(SITE, '_build-history', LEAGUE_SLUG);
const PORT = Number(arg('port')) || 8088;
const URL = IS_DEFAULT_LEAGUE
  ? `http://localhost:${PORT}/`
  : `http://localhost:${PORT}/?league=${encodeURIComponent(LEAGUE_SLUG)}`;

const DATA_FILES = [
  'bye-weeks.json',
  'friend-report.json',
  'league.json',
  'matchup-history.json',
  'pbp-manifest.json',
  'pbp-seed.json',
  'pbp-snapshot.json',
];
// 前端渲染脚本/样式变化也会改变长图内容（如图标、事件排版），必须纳入指纹，
// 否则数据未变时版本号不变，浏览器会缓存旧长图。
const ASSET_FILES = [
  'index.html',
  'entries/main.js',
  'shared/utils.js',
  'shared/site-nav.js',
  'league-registry.js',
  'fusion.js',
  'weekly-report.js',
  'pbp-legacy.js',
  'pbp-svg.js',
  'pbp-chart.js',
  'standings.js',
  'match-detail.js',
  'app.js',
  'skin-friend.css',
  'skin-classic.css',
  'style.css',
  'theme.css',
  // 长图模板与表头/表尾素材变化必须触发重建，避免旧图因数据指纹未变被复用。
  'longreport.cjs',
  'assets/jffl-logo.webp',
  'assets/jffl-qrcode.png',
];

function say(...a) {
  console.log(...a);
}
function fail(msg) {
  console.error('BUILD_FAIL ' + msg);
  process.exit(1);
}
function sha(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}
function resolveDataFile(file) {
  const p = path.join(DATA, file);
  if (fs.existsSync(p)) return p;
  if (file === 'bye-weeks.json') {
    const shared = path.join(SHARED_DATA, file);
    if (fs.existsSync(shared)) return shared;
  }
  return p;
}
function readJson(file) {
  const p = resolveDataFile(file);
  if (!fs.existsSync(p)) fail('缺少数据文件：' + file);
  try {
    return JSON.parse(fs.readFileSync(p, 'utf8'));
  } catch (e) {
    fail('数据文件解析失败：' + file + ' — ' + e.message);
  }
}
function dataFingerprint() {
  const h = crypto.createHash('sha256');
  for (const f of DATA_FILES.slice().sort()) {
    const p = resolveDataFile(f);
    if (!fs.existsSync(p)) fail('缺少数据文件：' + f);
    h.update(f);
    h.update(fs.readFileSync(p));
  }
  for (const f of ASSET_FILES.slice().sort()) {
    const p = path.join(SITE, f);
    if (fs.existsSync(p)) {
      h.update(f);
      h.update(fs.readFileSync(p));
    }
  }
  if (TZ !== 'Asia/Shanghai') h.update(`tz=${TZ}\n`);
  return h.digest('hex');
}
function validateData() {
  const friend = readJson('friend-report.json');
  const league = readJson('league.json');
  const manifest = readJson('pbp-manifest.json');
  const snapshot = readJson('pbp-snapshot.json');
  const bye = readJson('bye-weeks.json');
  const hist = readJson('matchup-history.json');
  readJson('pbp-seed.json');

  if (!friend || typeof friend.markdown !== 'string' || !friend.markdown.trim())
    fail('friend-report.markdown 为空');
  if (!Number.isFinite(friend.season) || !Number.isFinite(friend.week))
    fail('friend-report 缺 season/week');
  if (!league || !Array.isArray(league.teams) || !league.teams.length) fail('league.teams 为空');
  if (!Array.isArray(league.matchups) || !league.matchups.length) fail('league.matchups 为空');
  if (!bye || typeof bye !== 'object') fail('bye-weeks 格式异常');
  if (!hist || typeof hist !== 'object') fail('matchup-history 格式异常');

  if (!manifest || !Array.isArray(manifest.allowedIds) || !manifest.allowedIds.length)
    fail('pbp-manifest.allowedIds 为空');
  if (!snapshot || (Array.isArray(snapshot) && !snapshot.length)) fail('pbp-snapshot 为空');

  const ids = manifest.allowedIds.slice().sort((a, b) => a - b);
  const sameWeek = manifest.week == null || league.week == null || manifest.week === league.week;
  const twoSidedIds = new Set(
    league.matchups
      .filter((m) => m?.sides?.home?.teamId != null && m?.sides?.away?.teamId != null)
      .map((m) => m.id)
  );
  const snapshotMatchupIds = new Set(
    Array.isArray(snapshot?.matchups)
      ? snapshot.matchups.map((m) => m?.id).filter((id) => Number.isInteger(id) && id > 0)
      : []
  );

  for (let i = 0; i < ids.length; i++) {
    if (i > 0 && ids[i] === ids[i - 1])
      fail('pbp-manifest.allowedIds 有重复：' + JSON.stringify(ids));
    if (sameWeek) {
      if (!twoSidedIds.has(ids[i]))
        fail('pbp-manifest.allowedIds 含无效或轮空对局：' + JSON.stringify(ids));
    } else if (
      !Number.isInteger(ids[i]) ||
      ids[i] <= 0 ||
      (snapshotMatchupIds.size > 0 && !snapshotMatchupIds.has(ids[i]))
    ) {
      fail('pbp-manifest.allowedIds 与跨周 pbp-snapshot 不一致：' + JSON.stringify(ids));
    }
  }
  const regularAllTwoSided =
    sameWeek &&
    twoSidedIds.size === league.matchups.length &&
    league.matchups.every((m) => !m?.playoffTierType || m.playoffTierType === 'NONE');
  if (regularAllTwoSided) {
    for (let i = 1; i < ids.length; i++)
      if (ids[i] !== ids[i - 1] + 1) fail('pbp-manifest.allowedIds 不连续：' + JSON.stringify(ids));
  }

  const snapSha = sha(fs.readFileSync(path.join(DATA, 'pbp-snapshot.json')));
  if (!manifest.snapshotSha256 || manifest.snapshotSha256 !== snapSha)
    fail('pbp-manifest.snapshotSha256 与 pbp-snapshot.json 不一致：' + snapSha.slice(0, 16));

  return { season: friend.season, week: friend.week, allowedIds: ids };
}
// 事件质量守卫：只允许真实 NFL 档位（category=play）进入构建与部署链路，
// 且事件主语必须属于该 Fantasy 对局任一队的阵容。
// 任何 model / 待核实 / 未知 category / 阵容外球员都视为交付未完成，直接 BUILD_FAIL。
function guardJumpEvents() {
  const p = path.join(DATA, 'pbp-snapshot.json');
  if (!fs.existsSync(p)) fail('事件质量守卫找不到 pbp-snapshot.json');
  let snap;
  try {
    snap = JSON.parse(fs.readFileSync(p, 'utf8'));
  } catch (e) {
    fail('事件质量守卫解析快照失败：' + e.message);
  }
  const league = readJson('league.json');
  const teams = new Map(
    (league && Array.isArray(league.teams) ? league.teams : []).map((t) => [t.id, t])
  );
  const list = Array.isArray(snap && snap.matchups) ? snap.matchups : [];
  let total = 0;
  const bad = [];
  for (const m of list) {
    const je = m && m.pbpCurve && m.pbpCurve.jumpEvents;
    if (!Array.isArray(je)) continue;
    const rosterNames = [];
    const rosterFull = new Set();
    for (const side of ['away', 'home']) {
      const t = teams.get(m[side + 'TeamId']);
      if (t && Array.isArray(t.roster))
        for (const pl of t.roster)
          if (typeof pl.name === 'string') {
            rosterNames.push(pl.name.toLowerCase().split(/\s+/));
            rosterFull.add(pl.name.trim().toLowerCase());
          }
    }
    for (const e of je) {
      total++;
      if (!e || e.category !== 'play') {
        bad.push(
          `对局 ${m.id} / 节点 ${e ? e.pointIndex : '?'}（category=${e ? String(e.category) : 'null'}，${e ? String(e.label || '').slice(0, 30) : '空条目'}）`
        );
        continue;
      }
      const actor = typeof e.actor === 'string' ? e.actor : '';
      const last = actor.split('.').pop().trim().toLowerCase();
      // 全名匹配兼容 D/ST 这类含空格的队名（如「Eagles D/ST」），姓氏匹配覆盖普通球员。
      const inRoster =
        !!last &&
        (rosterFull.has(actor.trim().toLowerCase()) ||
          rosterNames.some((parts) => parts.includes(last)));
      // 2026-12-09：阵容外事件(isContext=true)全部禁止——不属于本对局、不归因胜率。
      if (e.isContext === true || e.rosterSide === null || e.rosterSide === undefined)
        bad.push(
          `对局 ${m.id} / 节点 ${e.pointIndex} 阵容外事件不得进入事件列表（${String(e.label || '').slice(0, 30)}）`
        );
      else if (!inRoster)
        bad.push(
          `对局 ${m.id} / 节点 ${e.pointIndex} 事件主语「${actor || '空'}」不属于本对局任一阵容（${String(e.label || '').slice(0, 30)}）`
        );
    }
  }
  if (bad.length)
    fail('事件质量守卫：' + bad.length + ' 项不合格，阻断构建与部署 → ' + bad.join('；'));
  say(
    '事件质量守卫通过：' +
      list.length +
      ' 组 / ' +
      total +
      ' 条事件均归属本对局阵容；阵容外事件已全部排除。'
  );
}
function pingServer() {
  return new Promise((resolve) => {
    const req = http.get(URL, (r) => {
      r.resume();
      resolve(r.statusCode === 200);
    });
    req.setTimeout(1500, () => {
      req.destroy();
      resolve(false);
    });
    req.on('error', () => resolve(false));
  });
}
function startServer() {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const child = spawn(py, ['-m', 'http.server', String(PORT)], { cwd: SITE, stdio: 'ignore' });
  return child;
}
function waitForServer(child, tries = 20) {
  return (async () => {
    for (let i = 0; i < tries; i++) {
      if (await pingServer()) return true;
      if (child && child.exitCode !== null) return false;
      await new Promise((r) => setTimeout(r, 500));
    }
    return false;
  })();
}
function runGenerator() {
  return new Promise((resolve, reject) => {
    let env = { ...process.env };
    // 解析依赖路径：Windows 下 execFileSync('npm') 常因 npm.cmd 而静默失败，
    // 不能只靠它；优先用当前 node 可执行文件的同级 node_modules（即全局安装目录）。
    const candidates = [
      path.join(path.dirname(process.execPath), 'node_modules'),
      path.join(SITE, 'node_modules'),
      path.join(ROOT, 'node_modules'),
    ];
    try {
      const g = execFileSync(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['root', '-g'], {
        encoding: 'utf8',
        shell: process.platform === 'win32',
      });
      if (g && g.trim()) candidates.unshift(g.trim());
    } catch (_) {
      /* 其余候选路径继续生效 */
    }
    const need = candidates.filter((p) => fs.existsSync(p));
    if (need.length) env.NODE_PATH = need.join(path.delimiter);
    const child = spawn(
      process.execPath,
      [path.join(SITE, 'longreport.cjs'), '--out=' + TMP_PNG, '--url=' + URL, '--tz=' + TZ],
      {
        cwd: SITE,
        env,
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    );
    let out = '';
    child.stdout.on('data', (d) => {
      out += d;
      process.stdout.write(d);
    });
    child.stderr.on('data', (d) => {
      out += d;
      process.stderr.write(d);
    });
    const timer = setTimeout(() => child.kill('SIGTERM'), 300000);
    child.on('error', reject);
    child.on('close', (code) => {
      clearTimeout(timer);
      resolve({ code, out });
    });
  });
}
async function validatePng(file) {
  let sharp;
  try {
    sharp = require('sharp');
    sharp.cache(false);
    sharp.concurrency(1);
  } catch (e) {
    fail('sharp 不可用：' + e.message);
  }
  const meta = await sharp(file, { sequentialRead: true, limitInputPixels: false }).metadata();
  if (meta.format !== 'png' || meta.width !== 2040 || meta.height < 1000)
    fail('PNG 尺寸异常：' + meta.width + 'x' + meta.height);
  const bytes = fs.statSync(file).size;
  if (bytes < 1000000) fail('PNG 体积异常：' + bytes + ' 字节');
  const { data, info } = await sharp(file, { sequentialRead: true, limitInputPixels: false })
    .resize({ width: 120 })
    .raw()
    .toBuffer({ resolveWithObject: true });
  let ink = 0;
  for (let i = 0; i < data.length; i += info.channels) {
    if (data[i] > 55 || data[i + 1] > 60 || data[i + 2] > 75) ink++;
  }
  const ratio = ink / (data.length / info.channels);
  if (ratio < 0.02) fail('PNG 疑似空白图：非背景像素占比 ' + (ratio * 100).toFixed(2) + '%');
  return { width: meta.width, height: meta.height, bytes, inkRatio: ratio };
}
function publish(pngMeta, fp, info) {
  if (!fs.existsSync(HISTORY)) fs.mkdirSync(HISTORY, { recursive: true });
  if (fs.existsSync(PNG)) {
    let old = 'unknown';
    if (fs.existsSync(STATE_FILE)) {
      try {
        old = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')).dataFingerprint || 'unknown';
      } catch (_) {
        /* 状态文件损坏时仍可备份旧图 */
      }
    }
    const backup = path.join(HISTORY, `周报长图.${old}.png`);
    if (!fs.existsSync(backup)) fs.copyFileSync(PNG, backup);
  }
  fs.copyFileSync(TMP_PNG, PNG);
  fs.unlinkSync(TMP_PNG);
  const state = {
    dataFingerprint: fp,
    version: fp.slice(0, 12),
    builtAt: new Date().toISOString(),
    pngSha256: sha(fs.readFileSync(PNG)),
    pngBytes: pngMeta.bytes,
    width: pngMeta.width,
    height: pngMeta.height,
    season: info.season,
    week: info.week,
    allowedIds: info.allowedIds,
  };
  fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2) + '\n');
  fs.writeFileSync(
    INFO_FILE,
    JSON.stringify(
      {
        version: state.version,
        week: state.week,
        season: state.season,
        builtAt: state.builtAt,
        bytes: state.bytes ?? state.pngBytes,
      },
      null,
      2
    ) + '\n'
  );
  return state;
}

// 发布整理：把开发临时文件移出站点目录（不删除，归档到项目根），
// 避免部署时把探针/裁图/备份一并上传。只归档已知前缀，绝不碰运行必需文件。
function preparePublish() {
  const ARCHIVE = path.join(ROOT, '_publish_archive');
  if (!fs.existsSync(ARCHIVE)) fs.mkdirSync(ARCHIVE, { recursive: true });
  const patterns = [
    /^_probe\d*\.cjs$/,
    /^_test_download\d*\.cjs$/,
    /^_r_.*\.png$/,
    /^_rank_.*\.png$/,
    /^_rb_.*\.png$/,
    /^_seg\d+\.png$/,
    /^_s\d+\.png$/,
    /^_chk_.*\.png$/,
    /^_preview_.*\.png$/,
    /^_restored_.*\.png$/,
    /^_scale_test\.html$/,
    /^_zoom_test\.html$/,
    /^_dl_test.*/,
    /^_build-history$/,
    /^_backup_old_longreport_113\.cjs$/,
    /^_backup_周报长图_.*\.png$/,
    /^_backup_before_longreport$/,
    /^.*\.bak_.*$/,
    /^.*\.baseline\.css$/,
  ];
  const moved = [];
  for (const name of fs.readdirSync(SITE)) {
    if (!patterns.some((re) => re.test(name))) continue;
    const src = path.join(SITE, name),
      dst = path.join(ARCHIVE, name);
    if (fs.existsSync(dst)) {
      let i = 2;
      while (fs.existsSync(path.join(ARCHIVE, name + '.' + i))) i++;
      fs.renameSync(src, path.join(ARCHIVE, name + '.' + i));
    } else fs.renameSync(src, dst);
    moved.push(name);
  }
  return moved;
}

(async () => {
  if (!fs.existsSync(SITE)) fail('找不到站点目录：' + SITE);
  // 守卫置于所有分支之前：NO_CHANGE / --publish-ready / 正式构建都必须先过质量门槛。
  guardJumpEvents();
  if (PUBLISH_READY) {
    const moved = preparePublish();
    const remain = fs.readdirSync(SITE);
    const need = [
      'index.html',
      'weekly-report.js',
      'longreport.cjs',
      'build-long.cjs',
      '周报长图.png',
      'build-info.json',
      '.build-state.json',
      'assets',
      'data',
    ];
    const missing = need.filter((f) => !remain.includes(f));
    if (missing.length) fail('发布整理后缺少必需文件：' + missing.join(', '));
    say(
      'PUBLISH_READY 归档 ' +
        moved.length +
        ' 项临时文件；站点目录保留 ' +
        remain.length +
        ' 项必需内容。'
    );
    return;
  }
  const fp = dataFingerprint();
  const prev = fs.existsSync(STATE_FILE) ? JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')) : null;
  const pngOk = fs.existsSync(PNG) && fs.statSync(PNG).size > 1000000;
  if (!FORCE && prev && prev.dataFingerprint === fp && pngOk) {
    say('NO_CHANGE v=' + prev.version + ' 数据指纹未变且成品有效，跳过构建（零算量）。');
    return;
  }
  const info = validateData();
  say(
    '数据校验通过：season=' +
      info.season +
      ' week=' +
      info.week +
      ' 曲线组=' +
      info.allowedIds.join(',') +
      ' 指纹=' +
      fp.slice(0, 12)
  );
  if (DRY) {
    say('DRY_RUN 构建将被触发（--dry-run 未执行生成）。');
    return;
  }

  let server = null;
  if (!(await pingServer())) {
    server = startServer();
    if (!(await waitForServer(server))) {
      if (server) server.kill();
      fail('本地预览服务无法启动：' + URL);
    }
  }
  try {
    const res = await runGenerator();
    if (res.code !== 0) fail('生成器退出码 ' + res.code);
    const pngMeta = await validatePng(TMP_PNG);
    const state = publish(pngMeta, fp, info);
    say(
      'BUILT v=' +
        state.version +
        ' ' +
        state.width +
        'x' +
        state.height +
        ' ' +
        state.pngBytes +
        ' bytes 非背景像素=' +
        (pngMeta.inkRatio * 100).toFixed(1) +
        '%'
    );
    say('发布完成：' + PNG);
  } finally {
    if (server && server.exitCode === null) server.kill();
  }
})().catch((e) => fail(e && e.stack ? e.stack : String(e)));
