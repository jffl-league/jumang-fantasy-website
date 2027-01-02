import '../shared/utils.js';
import '../shared/site-nav.js';
import '../league-registry.js';
import '../consolation-ladder.js';
import '../playoffs.js';
import '../seat-status.js';
import '../win-trend.js';
import '../match-card.js';
import '../weekly-report.js';
import '../pbp-legacy.js';
import '../pbp-svg.js';
import '../pbp-chart.js';
import '../dual-sync.js';
import '../fusion.js';
import '../standings.js';
import '../match-detail.js';
import '../scoring/archive.js';
import '../scoring/store.js';
import '../scoring/seed.js';
import '../scoring/viewer.js';
import '../app.js';
import '../pwa.js';

// 模块脚本在 HTML 解析后执行，统一由页面入口启动首页。
globalThis.JFFLMainApp.init();
