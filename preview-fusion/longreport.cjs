/*
 * JFFL 周报长图生成器 — 屏幕截图 + 拼接方案
 *
 * 原理：打开融合版页面 → 页面真实渲染各组件（积分榜/对局盘/红黑榜/各对局PBP+槽位对决）
 *       → 用 CDP captureBeyondViewport 对真实渲染的 DOM 逐块原生截图（deviceScaleFactor=2）
 *       → sharp 纵向拼接成完整长图 PNG。
 *
 * 与旧方案（html-to-image SVG 序列化）的区别：
 *   - 不需要把 528 张图内嵌为 dataURL（无跨域 taint / 无资源耗尽）
 *   - 不需要 canvas（无 16384/32767 高度上限）
 *   - 每块是浏览器原生渲染的真实像素，精度由 deviceScaleFactor 保证
 *
 * 用法： node longreport.cjs [--out=输出路径] [--url=页面地址] [--width=1020] [--ratio=2] [--tz=Asia/Shanghai]
 */
const puppeteer = require('puppeteer-core');
const sharp = require('sharp');
sharp.cache(false);
sharp.concurrency(1);
const fs = require('fs');
const os = require('os');
const path = require('path');

const OUT =
  process.argv.find((a) => a.startsWith('--out='))?.slice(6) ||
  path.join(__dirname, '周报长图.png');
const URL = process.argv.find((a) => a.startsWith('--url='))?.slice(6) || 'http://localhost:8088/';
const CAPTURE_W = Number(process.argv.find((a) => a.startsWith('--width='))?.slice(8)) || 1020; // CSS 宽
const SCALE = Number(process.argv.find((a) => a.startsWith('--ratio='))?.slice(8)) || 2; // devicePixelRatio
const TZ = process.argv.find((a) => a.startsWith('--tz='))?.slice(5) || 'Asia/Shanghai';
const CHUNK_CSS = 3000; // 每块截图最大 CSS 高（浏览器原生截图无上限，但分块更稳）
const MARGIN = 36; // 整图四周留白（CSS px），内容等比缩小让出空间

function resolveChromePath() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const candidatesByPlatform = {
    darwin: [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    ],
    win32: [
      'C:/Program Files/Google/Chrome/Application/chrome.exe',
      'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
      'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    ],
    linux: [
      '/usr/bin/google-chrome',
      '/usr/bin/google-chrome-stable',
      '/usr/bin/chromium',
      '/usr/bin/chromium-browser',
    ],
  };
  const candidates = candidatesByPlatform[process.platform] || [];
  const found = candidates.find((p) => fs.existsSync(p));
  if (!found) {
    throw new Error(
      '未找到 Chrome/Chromium 可执行文件，请安装 Chrome 或设置 CHROME_PATH 环境变量。'
    );
  }
  return found;
}

async function main() {
  const chrome = resolveChromePath();
  const tmpProfile = path.join(os.tmpdir(), `jffl_longreport_${Date.now()}_${process.pid}`);
  fs.mkdirSync(tmpProfile, { recursive: true });
  const browser = await puppeteer.launch({
    executablePath: chrome,
    headless: true,
    pipe: true,
    userDataDir: tmpProfile,
    args: [
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      '--force-device-scale-factor=' + SCALE,
    ],
  });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: CAPTURE_W, height: 900, deviceScaleFactor: SCALE });
    if (typeof page.emulateTimezone === 'function') {
      await page.emulateTimezone(TZ).catch(() => {});
    }
    let targetUrl = URL;
    try {
      const parsed = new globalThis.URL(URL);
      if (!parsed.searchParams.has('tz')) parsed.searchParams.set('tz', TZ);
      targetUrl = parsed.toString();
    } catch {
      /* keep raw URL if unparseable */
    }
    await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page
      .waitForFunction(
        () =>
          document.querySelectorAll('#matches .match-card').length > 0 ||
          Boolean(document.querySelector('#matches .empty-state')),
        { timeout: 15000 }
      )
      .catch(() => {});
    await page.evaluate(async () => {
      const pbp = /** @type {any} */ (globalThis).JFFLPbpChart;
      const reg = /** @type {any} */ (globalThis).JFFLLeagueRegistry;
      const active = reg && typeof reg.getActive === 'function' ? reg.getActive() : null;
      if (pbp && typeof pbp.loadSnapshot === 'function') {
        await Promise.race([
          pbp.loadSnapshot({ dataDir: active?.dataDir }),
          new Promise((r) => setTimeout(r, 15000)),
        ]);
      } else if (pbp && typeof pbp.ready === 'function') {
        await Promise.race([pbp.ready(), new Promise((r) => setTimeout(r, 15000))]);
      }
      await new Promise((r) => setTimeout(r, 400)); // 让可选战报与异步 DOM 渲染稳定
    });

    // 1. 构建长图容器：克隆页面真实组件，zoom 等比缩放到内容宽（CAPTURE_W - 2*MARGIN）
    const info = await page.evaluate(
      async (CAPTURE_W, MARGIN) => {
        const CONTENT_W = CAPTURE_W - 2 * MARGIN;
        const body = document.createElement('div');
        body.id = 'lr-page';
        body.style.cssText =
          'width:' +
          CAPTURE_W +
          'px;background:#0f172a;position:absolute;left:0;top:0;z-index:99999;';
        const _season = (typeof league !== 'undefined' && league && league.season) || 2026;
        const week = (typeof league !== 'undefined' && league && league.week) || 13;
        const regApi =
          /** @type {any} */ (globalThis).JFFLLeagueRegistry &&
          typeof (/** @type {any} */ (globalThis).JFFLLeagueRegistry.getActive) === 'function'
            ? /** @type {any} */ (globalThis).JFFLLeagueRegistry.getActive()
            : null;
        const brandTitle =
          (typeof league !== 'undefined' && league && league.leagueName) ||
          regApi?.brand?.title ||
          '巨蟒橄榄球范特西联盟';
        const brandCode = regApi?.brand?.code || 'JFFL';
        const brandEst = regApi?.brand?.established || 2026;
        const brandLogo = regApi?.brand?.logo || 'assets/jffl-logo.webp';
        // 表头：顶部页眉（Logo + 联盟名称，左对齐），下方「每周战报」+ 具体周次（左对齐），两段之间留较大间距。
        const header = document.createElement('div');
        header.className = 'lr-header';
        header.innerHTML = `<div class="lr-header-main"><img class="lr-header-logo" src="${esc(brandLogo)}" alt="${esc(brandTitle)}"><div class="lr-header-brand"><strong>${esc(brandTitle)}</strong><span>${esc(brandCode)} · EST. ${esc(brandEst)}</span></div></div><div class="lr-report-title"><strong>每周战报</strong><span>第 ${week} 周</span></div>`;
        body.appendChild(header);
        const sec = (t, el) => {
          const d = document.createElement('div');
          d.className = 'lr-block';
          if (t) {
            const h = document.createElement('h2');
            h.textContent = t;
            d.appendChild(h);
          }
          if (el) d.appendChild(el);
          return d;
        };
        // 1) 积分榜（表格用 width:100% 填充容器，不额外 zoom）——用户要求：积分榜第一
        const rank = document.querySelector('#standings .ranking-wrap table.standings-table');
        if (rank) {
          const c = /** @type {HTMLElement} */ (rank.cloneNode(true));
          c.style.width = '100%';
          c.style.zoom = '1';
          c.style.margin = '0';
          body.appendChild(sec('🏆 联赛积分榜与季后赛形势', c));
        }
        // 2) 对局推演大盘（参考图：4 个对局框一行，需等比缩放）——用户要求：推演大盘第二
        const grid = document.querySelector('#matches');
        if (grid) {
          const gc = document.createElement('div');
          gc.className = 'match-grid';
          gc.style.gridTemplateColumns = 'repeat(4,minmax(0,1fr))';
          Array.from(grid.querySelectorAll('.match-card')).forEach((card) =>
            gc.appendChild(card.cloneNode(true))
          );
          const k = CONTENT_W / gc.scrollWidth;
          gc.style.zoom = String(k);
          gc.style.margin = '0';
          body.appendChild(sec('⚔️ 本周所有对局推演大盘', gc));
        }
        // 3) 红黑榜（表格用 width:100% 填充容器，不额外 zoom；加 lr-rb 类以便长图样式命中）
        const rb = document.querySelector('#red-black-host .weekly-markdown');
        const rbTitle = '💥 本周首发红黑榜：超水平发挥 (Boom) vs 数据大缩水 (Bust)';
        if (rb && rb.querySelector('table')) {
          const t = rb.querySelector('table');
          const c = /** @type {HTMLElement} */ (t.cloneNode(true));
          c.classList.add('lr-rb');
          c.style.width = '100%';
          c.style.zoom = '1';
          c.style.margin = '0';
          body.appendChild(sec(rbTitle, c));
        } else {
          // 无战报数据时保留红黑榜区块，写明等待同步，避免整块空间消失。
          const ph = document.createElement('div');
          ph.className = 'lr-rb lr-wait';
          ph.style.cssText =
            'width:100%;padding:22px 24px;background:#162036;border:1px solid #334155;border-radius:10px;color:#a8b7cc;font-size:16px;line-height:1.8';
          ph.textContent =
            '本周比赛尚未开始。比赛结束后并完成数据同步后，这里会自动加载首发球员红黑榜数据。';
          body.appendChild(sec(rbTitle, ph));
        }
        // 4) 各对局 PBP 曲线 + 逐槽位对决（标题用球队图标+比分，替代"对局 #97"）
        const ids = Array.from(document.querySelectorAll('#matches .match-card')).map((c) =>
          Number(/** @type {HTMLElement} */ (c).dataset.match)
        );
        for (const id of ids) {
          const m = matches.find((x) => x.id === id);
          if (!m) continue;
          const h = m.sides.home && byId(m.sides.home.teamId),
            a = m.sides.away && byId(m.sides.away.teamId);
          const s = document.createElement('div');
          // 标题：客队图标 客队分 vs 主队分 主队图标
          const scoreOf = (side) =>
            m.sides[side]?.points != null ? Number(m.sides[side].points).toFixed(1) : '—';
          const logoImg = (t) =>
            t?.logo
              ? `<img class="lr-mlogo" src="${t.logo}" alt="${t.abbrev || ''}" width="34" height="34">`
              : `<span class="lr-mlogo-ph">${(t?.abbrev || '').slice(0, 2)}</span>`;
          const title = document.createElement('h2');
          title.className = 'lr-match-title';
          title.innerHTML = `<span class="lr-side">${logoImg(a)}<b>${esc(a?.name || '轮空')}</b></span><span class="lr-score">${scoreOf('away')} <i>vs</i> ${scoreOf('home')}</span><span class="lr-side"><b>${esc(h?.name || '轮空')}</b>${logoImg(h)}</span>`;
          s.appendChild(title);
          if (!a || !h) {
            body.appendChild(s);
            continue;
          }
          const disp = JFFLPbpChart.displayMatch(m, league);
          const pbpHtml = JFFLPbpChart.render(disp, stamp);
          if (pbpHtml) {
            const hd = document.createElement('div');
            hd.innerHTML = pbpHtml;
            const el = /** @type {HTMLElement | null} */ (hd.firstElementChild);
            if (el) {
              el.hidden = false;
              el.querySelectorAll('details').forEach((d) => {
                d.open = true;
                const sm = d.querySelector(':scope > summary');
                if (sm) sm.textContent = '关键胜率跃变事件（完整记录）';
              });
              s.appendChild(el);
            }
          } else {
            // 无逐档曲线时保留该对局的空间，写明等待同步。
            const hd = document.createElement('div');
            hd.innerHTML = JFFLPbpChart.placeholder();
            const el = /** @type {HTMLElement | null} */ (hd.firstElementChild);
            if (el) {
              el.hidden = false;
              s.appendChild(el);
            }
          }
          const sdHtml = slotDuel(h, a);
          if (sdHtml) {
            const hd = document.createElement('div');
            hd.innerHTML = sdHtml;
            const el = /** @type {HTMLElement | null} */ (hd.firstElementChild);
            if (el) {
              el.hidden = false;
              s.appendChild(el);
            }
          }
          body.appendChild(s);
        }
        // 表尾：官网二维码，扫码直达 https://jumangfantasyfootball.cn/
        const footer = document.createElement('div');
        footer.className = 'lr-footer';
        footer.innerHTML = `<img class="lr-footer-qr" src="assets/jffl-qrcode.png" alt="巨蟒范特西官网二维码"><div class="lr-footer-copy"><strong>扫码访问巨蟒范特西官网</strong><span>jumangfantasyfootball.cn</span></div>`;
        body.appendChild(footer);
        document.body.appendChild(body);
        // —— 注入压缩样式（只在长图副本内生效，不改原页面）——
        const style = document.createElement('style');
        style.textContent = `
      /* 整图 margin：内容等比缩小，四周留边 */
      #lr-page{width:${CAPTURE_W}px;padding:${MARGIN}px;box-sizing:border-box}
      /* 表头：上方「每周战报」大标题 + 具体周次，下方品牌行；表头与积分榜之间留明确间隙 */
      #lr-page .lr-header{display:flex;flex-direction:column;align-items:stretch;gap:34px;margin:0 0 34px;padding:26px 24px 22px;background:#111b2b;border:1px solid #334155;border-radius:14px}
      #lr-page .lr-report-title{display:flex;flex-direction:column;align-items:flex-start;gap:6px}
      #lr-page .lr-report-title strong{font-size:46px;line-height:1.1;color:#f8fafc;font-weight:800;letter-spacing:4px}
      #lr-page .lr-report-title span{font-size:30px;line-height:1.2;color:#facc15;font-weight:800;letter-spacing:2px}
      #lr-page .lr-header-main{display:flex;align-items:center;justify-content:flex-start;gap:14px;padding-bottom:18px;border-bottom:1px solid #334155;width:100%;min-width:0}
      #lr-page .lr-header-logo{width:56px;height:56px;object-fit:contain;flex:none}
      #lr-page .lr-header-brand{display:flex;flex-direction:column;gap:4px;min-width:0}
      #lr-page .lr-header-brand strong{font-size:26px;line-height:1.2;color:#e2e8f0;letter-spacing:.5px;font-weight:700;white-space:nowrap}
      #lr-page .lr-header-brand span{font-size:12px;letter-spacing:2.5px;color:#8fa3bd;font-weight:700;line-height:1.2}
      /* 表尾：官网二维码 */
      #lr-page .lr-footer{display:flex;align-items:center;justify-content:center;gap:24px;margin:24px 0 0;padding:22px;background:#111b2b;border:1px solid #334155;border-radius:14px}
      #lr-page .lr-footer-qr{width:220px;height:220px;object-fit:contain;background:#fff;border-radius:10px;padding:8px;box-sizing:border-box;flex:none}
      #lr-page .lr-footer-copy{display:flex;flex-direction:column;gap:8px;min-width:0}
      #lr-page .lr-footer-copy strong{font-size:22px;line-height:1.4;color:#f8fafc}
      #lr-page .lr-footer-copy span{font-size:16px;line-height:1.4;color:#fbbf24;overflow-wrap:anywhere}
      #lr-page .lr-block{margin:0 0 14px;padding:8px 0}
      #lr-page h2{font-size:23px;margin:4px 0 10px;line-height:1.3}
      /* 积分榜：行距 ×1.5（8px→12px 垂直内边距）+ 8 列填满 100% 均衡分布
         （第 8 列"当前席位"也要分配宽度，否则 table-layout:fixed 会把它挤成 0 不可见） */
      #lr-page .standings-table{table-layout:fixed;border-collapse:collapse;width:100%}
      #lr-page .standings-table th,#lr-page .standings-table td{padding:12px 8px;line-height:1.5;vertical-align:middle}
      /* 强制整列文字左对齐：主题 CSS 会把 td/strong 设为右对齐，导致大字（strong）靠右、
         小字（small，已设 block 左对齐）靠左，两者错位。strong 与 small 必须同一基线左对齐。 */
      #lr-page .standings-table th,#lr-page .standings-table td{ text-align:left }
      #lr-page .standings-table td strong,#lr-page .standings-table td span,
      #lr-page .standings-table td b,#lr-page .standings-table td em{ text-align:left;clear:both;float:none }
      #lr-page .standings-table th:nth-child(1){width:5%}
      #lr-page .standings-table th:nth-child(2){width:17%}
      #lr-page .standings-table th:nth-child(3){width:12%}
      #lr-page .standings-table th:nth-child(4){width:15%}
      #lr-page .standings-table th:nth-child(5){width:14%}
      #lr-page .standings-table th:nth-child(6){width:11%}
      #lr-page .standings-table th:nth-child(7){width:12%}
      #lr-page .standings-table th:nth-child(8){width:14%}
      /* 席位主标签（🏆锁定分区冠军/🔒席位稳固/⚡席位混战）保留；
         仅隐藏参考图里红笔划掉的第二行小字（季后赛资格已锁定/分区优势/当前季后赛区），
         其余列的富信息小字（分区战绩/近期/净胜/平均种子/分区冠%）一律保留 */
      #lr-page .standings-table td .seat-label{display:inline-flex;align-items:center;gap:4px}
      #lr-page .standings-table td .seat-label span:last-child{white-space:nowrap}
      #lr-page .standings-table td.seat-cell small{display:none}
      #lr-page .standings-table td .seat-cell .friend-only{display:none}
      /* 积分榜：所有接在大字后的小字另起一行（不只红圈那几处），大字保持内联，
         两行（大字行+小字行）在单元格内垂直居中；不额外撑高表格。
         克隆副本脱离 #standings 作用域，网页 style.css 里的 "small{display:block}" 不生效，需在此补齐。
         注意：strong 必须保持内联（参考图 "10 - 2 (83.3%)" 是一行），只有 small 是 block。 */
      #lr-page .standings-table td small{display:block;margin-top:3px;text-align:left;line-height:1.4}
      #lr-page .standings-table td small.metric-positive{color:#8ad49e}
      #lr-page .standings-table td small.metric-negative{color:#ec9699}
      #lr-page .standings-table td small{color:#91a3b8}
      /* 季后赛概率列颜色与粗度：采用网页 odds-* 配色 */
      #lr-page .standings-table td strong.odds-high{color:#73c6a6;font-weight:750}
      #lr-page .standings-table td strong.odds-medium{color:#f0c363;font-weight:750}
      #lr-page .standings-table td strong.odds-low{color:#c1cedc;font-weight:750}
      #lr-page .standings-table td .odds-track{display:block;width:72px;max-width:100%;height:3px;background:#425063;margin:5px 0 3px;border-radius:2px;overflow:hidden}
      #lr-page .standings-table td .odds-track>span{display:block;height:100%;background:#67b9d9}
      /* 当前席位列颜色与粗度：采用网页 seat-* 配色 */
      #lr-page .standings-table .seat-label{display:inline-flex;align-items:flex-start;gap:5px;line-height:1.6;font-weight:600;font-size:14px}
      #lr-page .standings-table .seat-label>span:first-child{flex-shrink:0}
      #lr-page .standings-table .seat-champion{color:#5cf29a}
      #lr-page .standings-table .seat-secure{color:#78cba8}
      #lr-page .standings-table .seat-favorite{color:#92d3b3}
      #lr-page .standings-table .seat-battle{color:#efc76c}
      #lr-page .standings-table .seat-chase{color:#86bedc}
      #lr-page .standings-table .seat-longshot{color:#b8bfcc}
      #lr-page .standings-table .seat-relegation{color:#f4a1a8}
      #lr-page .standings-table .seat-warning{color:#e8bd87}
      #lr-page .standings-table .seat-eliminated,#lr-page .standings-table .seat-neutral{color:#abb7c6}
      /* 红黑榜：列宽合计 100%（缩小 Boom↔Bust 中间空档）+ 行距与积分榜一致（12px）
         注意：克隆的 table 没有 .weekly-markdown 祖先，改用 .lr-rb 类命中 */
      #lr-page table.lr-rb{table-layout:fixed;border-collapse:collapse;width:100%}
      #lr-page table.lr-rb th,#lr-page table.lr-rb td{padding:12px 8px;line-height:1.5;vertical-align:middle}
      #lr-page table.lr-rb th:nth-child(1){width:5%}
      #lr-page table.lr-rb th:nth-child(2){width:19%}
      #lr-page table.lr-rb th:nth-child(3){width:11%}
      #lr-page table.lr-rb th:nth-child(4){width:15%}
      #lr-page table.lr-rb th:nth-child(5){width:19%}
      #lr-page table.lr-rb th:nth-child(6){width:11%}
      #lr-page table.lr-rb th:nth-child(7){width:20%}
      /* 对局标题：球队图标 + 比分（沿用现有字体与字号） */
      #lr-page .lr-match-title{display:flex;align-items:center;justify-content:space-between;gap:14px;font-size:20px}
      #lr-page .lr-match-title .lr-side{display:inline-flex;align-items:center;gap:10px;font-weight:600}
      #lr-page .lr-match-title .lr-score{font-size:22px;font-variant-numeric:tabular-nums;display:inline-flex;align-items:center;gap:8px}
      #lr-page .lr-match-title .lr-score i{font-style:normal;color:#64748b;font-size:14px}
      #lr-page .lr-mlogo{width:34px;height:34px;border-radius:6px;object-fit:contain}
      #lr-page .lr-mlogo-ph{display:inline-grid;place-items:center;width:34px;height:34px;background:#1e293b;border-radius:6px;font-size:11px;color:#94a3b8}
      /* slot-duel：压缩行距 */
      #lr-page .slot-duel{padding:12px;margin:8px 0}
      #lr-page .slot-duel .sd-row{padding:5px 7px;gap:7px}
      #lr-page .slot-duel .sd-name b{font-size:12px}
      #lr-page .slot-duel .sd-name small{font-size:10px}
      #lr-page .slot-duel .sd-photo .player-photo{width:40px;height:40px}
      /* PBP：压缩 */
      #lr-page .pbpx{padding:12px;margin:8px 0}
      #lr-page .pbpx-head h3{font-size:16px;margin:0}
      #lr-page .pbpx-sum{font-size:12px;margin:4px 0}
      #lr-page .pbpx-events li{font-size:11px;line-height:1.4;padding:2px 0}
      #lr-page .pbpx-events-wrap>summary{font-size:11px;color:#94a3b8;margin-top:8px}
      #lr-page .pbpx-events li>div>span{display:block}
    `;
        body.appendChild(style);
        // —— 删除每组的 Bench 和 IR ——
        body.querySelectorAll('.sd-group').forEach((g) => {
          const t = g.querySelector('.sd-group-title')?.textContent || '';
          if (/Bench|IR|替补|伤病/.test(t)) g.remove();
        });
        // —— 积分榜：保留完整 8 列（含"当前席位"列）。
        //    旧实现在这里把最后一列整个 remove 掉，导致长图积分榜缺"当前席位"列；
        //    现在按用户要求只隐藏该列的第二行小字（红笔划掉的"季后赛资格已锁定"等），
        //    由上方 CSS `td.seat-cell small{display:none}` 控制，列宽由 CSS 的 nth-child(8) 分配。 ——
        return {
          h: Math.ceil(body.getBoundingClientRect().height),
          blocks: body.children.length,
          imgs: body.querySelectorAll('img').length,
        };
      },
      CAPTURE_W,
      MARGIN
    );
    console.log('构建完成:', JSON.stringify(info));

    // 2. 等图片/字体（最多 12s 兜底，不阻塞截图）
    await page.evaluate(async () => {
      const imgs = /** @type {HTMLImageElement[]} */ (
        Array.from(document.querySelectorAll('#lr-page img'))
      );
      await Promise.race([
        Promise.all(
          imgs.map(
            (i) =>
              new Promise((r) => {
                if (i.complete && i.naturalWidth) return r();
                i.onload = i.onerror = r;
              })
          )
        ),
        new Promise((r) => setTimeout(r, 12000)),
      ]);
      if (document.fonts?.ready)
        await Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 3000))]);
    });
    await new Promise((r) => setTimeout(r, 500));

    // 3. 逐块 CDP 原生截图
    const totalH = info.h,
      chunks = [];
    let y = 0;
    while (y < totalH) {
      const h = Math.min(CHUNK_CSS, totalH - y);
      const buf = await page.screenshot({
        clip: { x: 0, y, width: CAPTURE_W, height: h },
        captureBeyondViewport: true,
      });
      chunks.push(buf);
      y += h;
      console.log('截图 y=' + y + ' (' + chunks.length + '块)');
    }

    // 4. sharp 拼接
    const composite = [];
    let off = 0;
    for (const buf of chunks) {
      const input = Buffer.from(buf);
      const meta = await sharp(input).metadata();
      composite.push({ input, top: off, left: 0 });
      off += meta.height;
    }
    const outW = CAPTURE_W * SCALE;
    await sharp({
      create: { width: outW, height: off, channels: 3, background: { r: 15, g: 23, b: 42 } },
    })
      .composite(composite)
      .png()
      .toFile(OUT);
    console.log('完成:', OUT, outW + 'x' + off);
  } finally {
    await browser.close();
    fs.rmSync(tmpProfile, { recursive: true, force: true });
  }
}
main().catch((e) => {
  console.error('生成失败:', e.message);
  process.exit(1);
});
