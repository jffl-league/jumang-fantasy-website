import '../shared/utils.js';
import '../shared/site-nav.js';
import '../atlas/scoring.js';
import '../atlas/radar.js';
import '../atlas/k-cards.js';
import '../atlas/panels-offense.js';
import '../atlas/panels-defense-k.js';
// 试验性数据中心模块由 app.js 在 ?center=1 时按需动态 import，默认图鉴不加载
import '../scoring/archive.js';
import '../scoring/store.js';
import '../scoring/seed.js';
import '../scoring/viewer.js';
import '../atlas/roster-view.js';
import '../atlas/center-bridge.js';
import '../atlas/app.js';

// 模块脚本在 HTML 解析后执行，统一由页面入口启动图鉴。
globalThis.JFFLAtlasApp.initAtlas();
